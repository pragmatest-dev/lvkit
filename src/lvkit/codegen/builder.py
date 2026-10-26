"""Main code generation builder - traversal and module assembly."""

from __future__ import annotations

import ast
import warnings
from collections import deque

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.models import AnyGraphNode, VIContext, VINode
from lvkit.models import LVTypeKind, Terminal, TypeNamer

from .ast_optimizer import optimize_module
from .ast_utils import (
    build_assign,
    build_type_checking_block,
    param_default_expr,
    parameter_names,
    parse_expr,
    result_field_names,
    to_function_name,
)
from .context import CodeGenContext
from .elementwise import LV_IMPORT, arrayify_module
from .error_handler import (
    ErrorHandlingPattern,
    build_clear_try_except,
    build_held_error_check,
    build_held_error_init,
    build_labview_error_import,
    build_merge_try_except,
    classify_error_node,
    find_error_path_ops,
    needs_error_handling,
)
from .global_module import build_global_module
from .import_resolver import ImportResolver
from .nodes import generate as generate_node


def build_module(
    vi_context: VIContext,
    vi_name: str,
    import_resolver: ImportResolver | None = None,
    has_parallel_branches: bool | None = None,
    graph: InMemoryVIGraph | None = None,
    soft_unresolved: bool = False,
    unresolved_sink: list[Exception] | None = None,
    data_files: dict[str, bytes] | None = None,
) -> str:
    """Build complete Python module from VI context.

    Args:
        vi_context: VIContext with inputs, outputs, etc.
        vi_name: Name of the VI (used for function name)
        import_resolver: Optional callable (subvi_name) -> import statement string
        has_parallel_branches: If True, enable held error model for parallel
                              branch error handling. If None, reads from vi_context.
        graph: The nx.MultiDiGraph. resolve() walks this directly.
        soft_unresolved: When True, unknown primitives / vi.lib VIs are
            emitted as inline `raise PrimitiveResolutionNeeded(...)` /
            `raise VILibResolutionNeeded(...)` statements instead of
            failing the build. Generated Python is syntactically valid;
            running it raises the same exception that hard mode would
            raise at codegen time.
        unresolved_sink: When a list, each resolution gap (unknown primitive /
            unmapped vi.lib VI) is appended to it as the constructed exception.
            `lvkit unresolved` uses this to batch-collect every gap in one pass.
        data_files: When a dict, every data file the module reads at run time (an
            array too large to write into the module) is added to it by file name;
            the caller writes each beside the module. Without it, a VI that needs
            one fails with an error saying so.

    Returns:
        Python source code as string
    """
    # Canonicalize the VI reference to its graph key (source path) ONCE, so every
    # downstream graph lookup (child_nodes, top_level_nodes, var_name_in_use,
    # clear_var_names) keys on the path directly instead of each re-resolving a
    # bare name -- and var_name_in_use no longer silently falls back to scanning
    # the whole graph when handed a bare filename. A no-op when already a key.
    if graph is not None:
        vi_name = graph.resolve_vi_name(vi_name)
        # Clear any var_name scratch a prior build left on the graph's terminals
        # so this build is idempotent (see InMemoryVIGraph.clear_var_names).
        # No-op on a freshly loaded graph.
        graph.clear_var_names(vi_name)

    # A Global VI is its controls: a module of state, not a function.
    if graph is not None and vi_context.properties.is_global_vi:
        vi_node = graph.get_graph_node(vi_name)
        assert isinstance(vi_node, VINode)
        return build_global_module(vi_node, import_resolver, data_files)

    # Initialize context with inputs and constants
    ctx = CodeGenContext.from_vi_context(
        vi_context,
        graph=graph,
        import_resolver=import_resolver,
        data_files=data_files,
        module_stem=to_function_name(vi_context.name),
    )
    ctx.vi_name = vi_name
    ctx.qualified_vi_name = vi_context.qualified_name
    ctx.soft_unresolved = soft_unresolved
    ctx.unresolved_sink = unresolved_sink
    for term in annotated_terminals(vi_context):
        ctx.import_types(term.lv_type, at_run_time=False)

    # Top-level diagram nodes in dataflow order. Emitters walk structure
    # contents from here via ``ctx.child_nodes`` / ``ctx.frame_children``.
    top_nodes: list[AnyGraphNode] = (
        ctx.graph.top_level_nodes(vi_name) if ctx.graph is not None else []
    )

    # Determine if we need error handling infrastructure (graph-driven).
    # True only if Merge Errors (prim 2147) exists in the VI's node tree.
    use_error_handling = needs_error_handling(top_nodes, ctx)
    ctx.use_held_error_model = use_error_handling

    # Generate function body
    body: list[ast.stmt] = []

    # Normalize unwired array inputs: they default to None (a mutable [] default
    # would be shared across calls), so map None -> [] up front, matching
    # LabVIEW's "unwired array input == empty array". `x or []` also folds an
    # already-empty list to [] harmlessly.
    parameters = [*vi_context.inputs, *vi_context.off_pane_inputs]
    body.extend(
        build_array_input_normalization(parameters, parameter_names(parameters))
    )

    # Add held error initialization if needed
    if use_error_handling:
        body.append(build_held_error_init())

    # Generate operation code
    body.extend(generate_body(top_nodes, ctx))

    # Final pass: broadcast numeric operators over array-valued operands that
    # were inlined (single-use) past the per-node element-wise hook.
    if arrayify_module(body, frozenset(ctx.array_vars)):
        ctx.imports.add(LV_IMPORT)

    # Add held error check before return if we have error handling
    if use_error_handling:
        body.append(build_held_error_check())

    # Add return statement
    return_stmt = build_return_stmt(vi_context, ctx)
    if return_stmt:
        body.append(return_stmt)

    # Build module structure
    module = build_module_ast(vi_context, vi_name, body, ctx, use_error_handling)

    # Optimize AST (duplicate imports, dead code)
    module = optimize_module(module)

    # Fix locations and unparse
    ast.fix_missing_locations(module)
    return ast.unparse(module)


def generate_body(
    operations: list[AnyGraphNode], ctx: CodeGenContext
) -> list[ast.stmt]:
    """Generate function body statements from operations.

    Uses tiered topological sort to identify parallel groups. Single-op
    tiers emit sequential code. Multi-op tiers are wrapped in
    concurrent.futures.ThreadPoolExecutor.

    Statements are tagged with the operation IDs that produced them so
    Clear Errors can scope its try/except to only the error-path ops.

    Args:
        operations: List of graph nodes to generate code for
        ctx: Code generation context

    Returns:
        List of AST statements
    """
    # Register self as the body generator for recursive calls
    # (case frames, loop bodies) without circular imports.
    ctx._body_generator = generate_body

    # Tagged statements: (set of op IDs, statement)
    tagged: list[tuple[set[str], ast.stmt]] = []

    # All operations passed here are top-level (nested structure contents
    # are fetched separately via ctx.child_nodes)
    tiers = topological_sort_tiered(operations, ctx)

    for tier in tiers:
        # Extract Clear Errors ops from the tier before dispatching
        clear_ops = [
            op for op in tier if classify_error_node(op) == ErrorHandlingPattern.CLEAR
        ]
        if clear_ops:
            clear_ids = {op.id for op in clear_ops}
            remaining = [op for op in tier if op.id not in clear_ids]
        else:
            remaining = tier

        # A ThreadPoolExecutor parallel tier is used ONLY when the held-error
        # model needs per-branch error holding. Otherwise independent nodes are
        # emitted SEQUENTIALLY in dataflow order: equivalent for by-value LabVIEW
        # dataflow (independent branches carry no shared mutable state), far more
        # idiomatic Python, and free of the per-branch return wiring that dropped
        # cross-branch inlined references (the `product`/UnboundLocal class).
        if remaining:
            if ctx.use_held_error_model and len(remaining) > 1:
                tier_ids = {op.id for op in remaining}
                stmts = _generate_parallel_tier(remaining, ctx)
                for s in stmts:
                    tagged.append((tier_ids, s))
            else:
                for node in remaining:
                    fragment = generate_node(node, ctx)
                    for s in fragment.statements:
                        tagged.append(({node.id}, s))
                    ctx.merge(fragment.bindings)
                    ctx.imports.update(fragment.imports)

        # Apply Clear Errors wrapping for each extracted clear op
        for clear_op in clear_ops:
            _apply_clear_wrapping(
                clear_op,
                operations,
                ctx,
                tagged,
            )

    return [stmt for _, stmt in tagged]


def _apply_clear_wrapping(
    clear_op: AnyGraphNode,
    all_ops: list[AnyGraphNode],
    ctx: CodeGenContext,
    tagged: list[tuple[set[str], ast.stmt]],
) -> None:
    """Apply scoped Clear Errors wrapping to tagged statements.

    Traces upstream from the Clear Errors' error input to find which
    operations are on its error wire, then wraps only those statements.
    Falls back to wrapping everything if no graph is available.
    """
    if not tagged:
        return

    # Clear Errors generates except LabVIEWError — ensure import
    ctx.imports.add("from lvkit.labview_error import LabVIEWError")

    error_op_ids = find_error_path_ops(clear_op, all_ops, ctx)

    if error_op_ids:
        # Scoped: wrap only statements from error-path operations. Statements
        # keep their dataflow order: each run of consecutive error-path
        # statements gets its own try block at that position, so a statement
        # that reads a wrapped statement's value still runs after it.
        result: list[tuple[set[str], ast.stmt]] = []
        run: list[ast.stmt] = []
        for op_ids, stmt in tagged:
            if op_ids & error_op_ids:
                run.append(stmt)
                continue
            if run:
                result.append(({clear_op.id}, build_clear_try_except(run)))
                run = []
            result.append((op_ids, stmt))
        if run:
            result.append(({clear_op.id}, build_clear_try_except(run)))
        tagged.clear()
        tagged.extend(result)
    else:
        # No graph or no upstream found — wrap everything
        all_stmts = [stmt for _, stmt in tagged]
        tagged.clear()
        tagged.append(
            ({clear_op.id}, build_clear_try_except(all_stmts)),
        )


def _generate_parallel_tier(
    tier: list[AnyGraphNode], ctx: CodeGenContext
) -> list[ast.stmt]:
    """Generate ThreadPoolExecutor block for parallel operations.

    Each branch function returns its produced values as a tuple.
    Futures capture the returns, and .result() unpacks them into
    the outer scope after the executor block completes.

    LabVIEW semantics:
    - By-value data: branches get copies, return new values via future
    - By-reference data (classes, refnums): shared, mutations visible
      across branches via closure capture
    - Shift registers: loop-scoped state, accessible to all branches
    """
    ctx.imports.add("import concurrent.futures")

    # Generate fragments for each op
    fragments = []
    for node in tier:
        fragment = generate_node(node, ctx)
        fragments.append(fragment)
        ctx.imports.update(fragment.imports)

    # Build function defs, submit calls, and future captures
    inner_stmts: list[ast.stmt] = []
    # Statements to emit AFTER the with block (future.result() unpacking)
    post_stmts: list[ast.stmt] = []
    # Track which fragments produce bindings that need returning
    branch_info: list[tuple[str, list[str]]] = []  # (future_var, [bound_var_names])

    for fragment in fragments:
        stmts = fragment.statements
        if not stmts:
            continue

        func_name = f"_branch_{ctx._branch_counter}"
        future_var = f"_f{ctx._branch_counter}"
        ctx._branch_counter += 1

        # Collect unique variable names this branch produces.
        # Include both direct identifiers (e.g., "result") and root
        # variables from dotted bindings (e.g., "result" from
        # "result.field") when the root was assigned in this branch.
        assigned_in_branch = _extract_assigned_names(stmts)
        raw_vars: list[str] = []
        for v in fragment.bindings.values():
            if not v or v in ("None", "True", "False"):
                continue
            root = v.split(".")[0] if "." in v else v
            if root.isidentifier() and root in assigned_in_branch:
                raw_vars.append(root)
        bound_vars = list(dict.fromkeys(raw_vars))

        body = list(stmts)

        # Add return statement if branch produces bindings
        if bound_vars:
            if len(bound_vars) == 1:
                return_value = ast.Name(id=bound_vars[0], ctx=ast.Load())
            else:
                return_value = ast.Tuple(
                    elts=[ast.Name(id=v, ctx=ast.Load()) for v in bound_vars],
                    ctx=ast.Load(),
                )
            body.append(ast.Return(value=return_value))

        func_def = ast.FunctionDef(
            name=func_name,
            args=ast.arguments(
                posonlyargs=[],
                args=[],
                vararg=None,
                kwonlyargs=[],
                kw_defaults=[],
                kwarg=None,
                defaults=[],
            ),
            body=body,
            decorator_list=[],
            returns=None,
        )
        inner_stmts.append(func_def)

        # _fN = _executor.submit(_branch_N); every branch is awaited after the
        # block so an error it raises reaches the caller.
        inner_stmts.append(
            ast.Assign(
                targets=[ast.Name(id=future_var, ctx=ast.Store())],
                value=_build_submit(ast.Name(id=func_name, ctx=ast.Load())),
            )
        )
        branch_info.append((future_var, bound_vars))

    # Always merge bindings — even when all ops produce zero statements.
    # Passthrough primitives (e.g., Variant To Data, inlined Subtract)
    # generate no code but carry critical bindings that downstream
    # tiers depend on for input resolution.
    for fragment in fragments:
        ctx.merge(fragment.bindings)

    if not inner_stmts:
        return []

    # Build the with statement
    with_stmt = ast.With(
        items=[
            ast.withitem(
                context_expr=ast.Call(
                    func=ast.Attribute(
                        value=ast.Attribute(
                            value=ast.Name(id="concurrent", ctx=ast.Load()),
                            attr="futures",
                            ctx=ast.Load(),
                        ),
                        attr="ThreadPoolExecutor",
                        ctx=ast.Load(),
                    ),
                    args=[],
                    keywords=[],
                ),
                optional_vars=ast.Name(id="_executor", ctx=ast.Store()),
            )
        ],
        body=inner_stmts,
    )

    # Build future.result() unpacking after the with block.
    # When held-error model is active, wrap each .result() call in
    # try/except so exceptions are captured and the first error is
    # raised at the merge point (LabVIEW Merge Errors semantics).
    for future_var, bound_vars in branch_info:
        result_expr = ast.Call(
            func=ast.Attribute(
                value=ast.Name(id=future_var, ctx=ast.Load()),
                attr="result",
                ctx=ast.Load(),
            ),
            args=[],
            keywords=[],
        )
        result_stmt: ast.stmt
        if not bound_vars:
            result_stmt = ast.Expr(value=result_expr)
        elif len(bound_vars) == 1:
            target = ast.Name(id=bound_vars[0], ctx=ast.Store())
            result_stmt = ast.Assign(targets=[target], value=result_expr)
        else:
            target = ast.Tuple(
                elts=[ast.Name(id=v, ctx=ast.Store()) for v in bound_vars],
                ctx=ast.Store(),
            )
            result_stmt = ast.Assign(targets=[target], value=result_expr)

        if ctx.use_held_error_model:
            # Wrap in try/except: _held_error = _held_error or e
            result_var = bound_vars[0] if len(bound_vars) == 1 else None
            post_stmts.append(build_merge_try_except(result_stmt, result_var))
        else:
            post_stmts.append(result_stmt)

    ast.fix_missing_locations(with_stmt)
    for stmt in post_stmts:
        ast.fix_missing_locations(stmt)

    return [with_stmt] + post_stmts


class _AssignedNameVisitor(ast.NodeVisitor):
    """Collects Name targets of Assign/AnnAssign (each name of an unpacking
    target too) anywhere in a statement tree, including inside nested blocks
    (while/for/if/with/try) -- e.g. a shift-register update assigned inside a
    while loop's body. Does NOT
    descend into nested function/lambda defs, which introduce their own
    scope (a name assigned there is not a name of the enclosing branch)."""

    def __init__(self) -> None:
        self.names: set[str] = set()

    def _add_target(self, target: ast.expr) -> None:
        if isinstance(target, ast.Name):
            self.names.add(target.id)
        elif isinstance(target, ast.Tuple | ast.List):
            for element in target.elts:
                self._add_target(element)
        elif isinstance(target, ast.Starred):
            self._add_target(target.value)

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            self._add_target(target)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if isinstance(node.target, ast.Name):
            self.names.add(node.target.id)
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        pass  # New scope -- do not descend.

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        pass  # New scope -- do not descend.

    def visit_Lambda(self, node: ast.Lambda) -> None:
        pass  # New scope -- do not descend.


def _extract_assigned_names(stmts: list[ast.stmt]) -> set[str]:
    """Extract variable names assigned anywhere in a list of statements.

    Walks into nested blocks (while/for/if/with/try) since a value bound
    by a node's CodeFragment may be assigned inside a loop body it
    generated (e.g. a shift-register update) rather than as a top-level
    statement of the fragment.
    """
    visitor = _AssignedNameVisitor()
    for stmt in stmts:
        visitor.visit(stmt)
    return visitor.names


def _build_submit(callable_expr: ast.expr) -> ast.Call:
    """Build _executor.submit(<callable_expr>) AST node."""
    return ast.Call(
        func=ast.Attribute(
            value=ast.Name(id="_executor", ctx=ast.Load()),
            attr="submit",
            ctx=ast.Load(),
        ),
        args=[callable_expr],
        keywords=[],
    )


def topological_sort_tiered(
    operations: list[AnyGraphNode], ctx: CodeGenContext
) -> list[list[AnyGraphNode]]:
    """Sort operations by data dependencies, returning parallel tiers.

    Returns a list of tiers. Each tier contains operations that have no
    data dependencies between them and can execute concurrently. Tiers
    must execute sequentially (each tier depends on prior tiers).
    """
    if not operations:
        return []

    op_by_id = {op.id: op for op in operations}
    dependencies: dict[str, set[str]] = {op.id: set() for op in operations}

    # Build output terminal → operation mapping
    output_to_op: dict[str, str] = {}
    for op in operations:
        for term in op.terminals:
            if term.direction == "output":
                output_to_op[term.id] = op.id

    # Build dependencies from data flow.
    # Trace through infrastructure nodes (sRN shift registers, tunnels)
    # to find the actual producing operation. Without this, operations
    # connected through sRN appear independent and land in the same
    # parallel tier, causing unresolved references.
    for op in operations:
        for term in op.terminals:
            if term.direction != "input":
                continue
            # Trace through graph edges to find producing operation. The trace
            # stays in the terminal's own VI: a subVI call is connected to the
            # called VI's terminals, and what feeds those belongs to other VIs.
            graph = ctx.graph
            home = graph.terminal_vi(term.id) if graph else None
            visited: set[str] = set()
            current = term.id
            while current not in visited:
                visited.add(current)
                source = ctx.get_source(current)
                if not source:
                    break
                src_term = source.src_terminal
                # The VI's own control is where a value starts: a wire that
                # also reaches the control (a local variable write) is not a
                # dependency of the nodes reading it.
                if source.src_parent_id == ctx.vi_name:
                    break
                if src_term in output_to_op:
                    dep_op_id = output_to_op[src_term]
                    if dep_op_id != op.id and dep_op_id in dependencies:
                        dependencies[op.id].add(dep_op_id)
                    break
                # Structure tunnels: source terminal's parent node may
                # be an operation even if the terminal isn't an "output".
                src_parent = source.src_parent_id
                if src_parent in op_by_id and src_parent != op.id:
                    dependencies[op.id].add(src_parent)
                    break
                if graph is None or graph.terminal_vi(src_term) != home:
                    break
                current = src_term

    # Tiered Kahn's algorithm — drain all ready ops per iteration
    tiers: list[list[AnyGraphNode]] = []
    ready: deque[str] = deque(op_id for op_id, deps in dependencies.items() if not deps)
    remaining = {op_id: set(deps) for op_id, deps in dependencies.items() if deps}

    while ready:
        # Drain all currently-ready ops into one parallel tier
        tier_ids = list(ready)
        ready.clear()
        tier = [op_by_id[oid] for oid in tier_ids if oid in op_by_id]
        if tier:
            tiers.append(tier)

        # Update remaining dependencies — newly ready ops go into next tier
        for completed_id in tier_ids:
            to_remove = []
            for other_id, deps in remaining.items():
                deps.discard(completed_id)
                if not deps:
                    ready.append(other_id)
                    to_remove.append(other_id)
            for r in to_remove:
                del remaining[r]

    # Add any remaining (circular dependencies) as a final tier
    circular = [op_by_id[oid] for oid in remaining if oid in op_by_id]
    if circular:
        tiers.append(circular)

    return tiers


def build_return_stmt(vi_context: VIContext, ctx: CodeGenContext) -> ast.Return | None:
    """Build return statement for function.

    Returns NamedTuple with output values resolved from context.
    Skips error cluster outputs - Python uses exceptions instead.
    """
    outputs = [*vi_context.outputs, *vi_context.off_pane_outputs]
    if not outputs:
        return None

    result_class = build_result_class_name(vi_context.name)
    field_names = result_field_names(vi_context.outputs, vi_context.off_pane_outputs)

    # Resolve output values, skipping error clusters
    keywords = []
    for out in outputs:
        if out.is_error_cluster:
            continue

        out_id = out.id
        var_name = field_names[out_id]

        # Try to resolve from context. resolve() returns an EXPRESSION string
        # (often compound, e.g. "low_000 + product" from an inlined output), so
        # parse it into a real AST — a bare ast.Name(id=expr) is malformed and
        # hides the variable loads from later passes (dead-code elimination then
        # deletes the assignments the return depends on).
        value = ctx.resolve(out_id)
        if value:
            value_ast: ast.expr = parse_expr(value)
        else:
            value_ast = ast.Constant(value=None)

        keywords.append(ast.keyword(arg=var_name, value=value_ast))

    # If all outputs were error clusters, return None
    if not keywords:
        return None

    return ast.Return(
        value=ast.Call(
            func=ast.Name(id=result_class, ctx=ast.Load()),
            args=[],
            keywords=keywords,
        )
    )


def build_module_ast(
    vi_context: VIContext,
    vi_name: str,
    body: list[ast.stmt],
    ctx: CodeGenContext,
    use_error_handling: bool = False,
) -> ast.Module:
    """Build complete module AST."""
    module_body: list[ast.stmt] = []

    # Imports
    module_body.extend(build_imports(vi_context, ctx, use_error_handling))

    # Result class
    spell = ctx.type_namer()
    result_class = build_result_class(vi_context, spell)
    if result_class:
        module_body.append(result_class)

    # Module-level helper functions generated for Formula Nodes.
    module_body.extend(ctx.formula_helpers)

    # Module-level globals for persistent per-call-site state
    # (uninitialized shift registers, First Call?). Sorted by name for
    # deterministic output — dict iteration order is insertion order, but
    # sorting removes any dependence on traversal order across the graph.
    for name in sorted(ctx.module_globals):
        module_body.append(ctx.module_globals[name])

    # Function definition
    func_def = build_function_def(vi_context, vi_name, body, spell)
    module_body.append(func_def)

    return ast.Module(body=module_body, type_ignores=[])


def build_imports(
    vi_context: VIContext,
    ctx: CodeGenContext,
    use_error_handling: bool = False,
) -> list[ast.stmt]:
    """Build import statements."""
    imports: list[ast.stmt] = []

    # Standard imports
    imports.append(
        ast.ImportFrom(
            module="__future__",
            names=[ast.alias(name="annotations", asname=None)],
            level=0,
        )
    )

    # Common imports (hardcoded — no try/except needed)
    common = ["from pathlib import Path", "from typing import Any, NamedTuple"]
    for imp in common:
        tree = ast.parse(imp)
        imports.extend(tree.body)

    # Add LabVIEWError import if using error handling
    if use_error_handling:
        imports.append(build_labview_error_import())

    # Context-accumulated imports
    for imp in sorted(ctx.imports):
        try:
            tree = ast.parse(imp)
            imports.extend(tree.body)
        except SyntaxError:
            warnings.warn(f"Skipping unparseable import: {imp!r}", stacklevel=2)

    imports.extend(build_type_checking_block(ctx.annotation_imports))
    return imports


def annotated_terminals(vi_context: VIContext) -> list[Terminal]:
    """The terminals whose types the module annotates: the parameters and the
    result fields. An error cluster is an exception, so it is neither."""
    return [
        term
        for term in (
            *vi_context.inputs,
            *vi_context.off_pane_inputs,
            *vi_context.outputs,
            *vi_context.off_pane_outputs,
        )
        if not term.is_error_cluster
    ]


def has_result_fields(vi_context: VIContext) -> bool:
    """True when the VI returns a value: some indicator is not an error cluster
    (an error is an exception, so it has no result field)."""
    return any(
        not out.is_error_cluster
        for out in (*vi_context.outputs, *vi_context.off_pane_outputs)
    )


def build_result_class(
    vi_context: VIContext, spell: TypeNamer | None = None
) -> ast.ClassDef | None:
    """Build NamedTuple result class.

    Skips error cluster outputs - Python uses exceptions instead.
    """
    if not has_result_fields(vi_context):
        return None
    outputs = [*vi_context.outputs, *vi_context.off_pane_outputs]

    class_name = build_result_class_name(vi_context.name)

    field_names = result_field_names(vi_context.outputs, vi_context.off_pane_outputs)

    # Build fields, skipping error clusters
    fields = []
    for out in outputs:
        if out.is_error_cluster:
            continue

        name = field_names[out.id]
        type_hint = out.python_type(spell)
        fields.append((name, type_hint))

    if len({name for name, _ in fields}) != len(fields):
        raise ValueError("Output labels collide after Python field normalization")

    # If all outputs were error clusters, no result class needed
    if not fields:
        return None

    # Build class body with type annotations
    class_body = []
    for name, type_hint in fields:
        ann = ast.AnnAssign(
            target=ast.Name(id=name, ctx=ast.Store()),
            annotation=parse_expr(type_hint),
            simple=1,
        )
        class_body.append(ann)

    if not class_body:
        class_body: list[ast.stmt] = [ast.Pass()]

    return ast.ClassDef(
        name=class_name,
        bases=[ast.Name(id="NamedTuple", ctx=ast.Load())],
        keywords=[],
        body=class_body,
        decorator_list=[],
    )


def build_function_def(
    vi_context: VIContext,
    vi_name: str,
    body: list[ast.stmt],
    spell: TypeNamer | None = None,
) -> ast.FunctionDef:
    """Build function definition."""
    # Name the function by the VI's DISPLAY name, not the raw vi_name (which in
    # single-VI generation is a filesystem path → a giant path-mangled name).
    # Callers import/call it as to_function_name(node.name) == the display name,
    # and the result class + return use vi_context.name too, so this keeps the
    # def, the return annotation, the call sites, and the imports all consistent.
    func_name = to_function_name(vi_context.name)

    # Build arguments
    args = build_args(vi_context.inputs, vi_context.off_pane_inputs, spell=spell)

    # Build return annotation
    returns = None
    if has_result_fields(vi_context):
        result_class = build_result_class_name(vi_context.name)
        returns = ast.Name(id=result_class, ctx=ast.Load())

    # Ensure non-empty body
    if not body:
        body = [ast.Pass()]

    return ast.FunctionDef(
        name=func_name,
        args=args,
        body=body,
        decorator_list=[],
        returns=returns,
    )


def build_args(
    inputs: list[Terminal],
    off_pane_inputs: list[Terminal] | None = None,
    names: dict[str, str] | None = None,
    spell: TypeNamer | None = None,
) -> ast.arguments:
    """Build function arguments from inputs.

    ``off_pane_inputs`` (front-panel controls that are not on the connector
    pane) become keyword-only parameters after the connector-pane ones, each
    defaulting to the control's saved default -- the value such a control holds
    when LabVIEW calls the VI as a subVI.

    ``names`` maps terminal id -> parameter name (``parameter_names`` over every
    control of the VI); when omitted it is computed over ``inputs`` and
    ``off_pane_inputs``.

    Skips error cluster inputs - Python uses exceptions instead.

    Every input gets a default, in connector-pane order. In LabVIEW any input
    terminal may be left unwired and then takes its own default value, so every
    generated parameter is optional-with-default — which also sidesteps Python's
    "non-default argument follows default argument" rule without reordering the
    parameters (reordering would desync positional callers, e.g. class-method
    dynamic dispatch, which pass arguments in connector-pane order). The default
    is the terminal's real connector-pane default when known, else the type
    default (e.g. 0 / '' / None).
    """
    args = []
    defaults = []
    if names is None:
        names = parameter_names([*inputs, *(off_pane_inputs or [])])

    for inp in inputs:
        if inp.is_error_cluster:
            continue

        # Arrays and anonymous clusters use a conservative None default.
        type_hint = inp.python_type(spell)
        if _is_array_input(inp) or _is_anonymous_cluster(inp):
            type_hint = f"{type_hint} | None"
        args.append(
            ast.arg(
                arg=names[inp.id],
                annotation=parse_expr(type_hint),
            )
        )
        defaults.append(param_default_expr(inp))

    kwonly_args = []
    kw_defaults: list[ast.expr | None] = []
    for ctl in off_pane_inputs or []:
        if ctl.is_error_cluster:
            continue
        type_hint = ctl.python_type(spell)
        if _is_array_input(ctl) or _is_anonymous_cluster(ctl):
            type_hint = f"{type_hint} | None"
        kwonly_args.append(
            ast.arg(
                arg=names[ctl.id],
                annotation=parse_expr(type_hint),
            )
        )
        kw_defaults.append(param_default_expr(ctl))

    return ast.arguments(
        posonlyargs=[],
        args=args,
        vararg=None,
        kwonlyargs=kwonly_args,
        kw_defaults=kw_defaults,
        kwarg=None,
        defaults=defaults,
    )


def _is_array_input(inp: Terminal) -> bool:
    """True for a non-error array/list-typed input parameter."""
    return (
        not inp.is_error_cluster
        and inp.lv_type is not None
        and inp.lv_type.kind == LVTypeKind.ARRAY
    )


def build_array_input_normalization(
    inputs: list[Terminal], names: dict[str, str]
) -> list[ast.stmt]:
    """`name = name or []` for each array input, so an unwired (None-defaulted)
    array behaves as LabVIEW's empty array instead of crashing on iteration."""
    stmts: list[ast.stmt] = []
    for inp in inputs:
        if not _is_array_input(inp):
            continue
        name = names[inp.id]
        stmts.append(build_assign(name, parse_expr(f"{name} or []")))
    return stmts


def _is_anonymous_cluster(term: Terminal) -> bool:
    lv_type = term.lv_type
    return (
        lv_type is not None
        and lv_type.kind == LVTypeKind.CLUSTER
        and not lv_type.typedef_name
        and not lv_type.classname
    )


def build_result_class_name(vi_name: str) -> str:
    """Build result class name from VI name."""
    base = to_function_name(vi_name)
    # Convert to CamelCase
    parts = base.split("_")
    camel = "".join(p.capitalize() for p in parts if p)
    return f"{camel}Result"
