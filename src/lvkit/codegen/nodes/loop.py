"""Code generator for loop structures (while, for)."""

from __future__ import annotations

import ast
import keyword

from lvkit.conversion_gap import ConversionGap
from lvkit.graph.models import ConstantNode, LoopNode
from lvkit.graph.shift_registers import pair_by_position
from lvkit.models import (
    LoopKind,
    LVType,
    LVTypeKind,
    Tunnel,
    TunnelMode,
)
from lvkit.parser.constants import TUNNEL_CLASS_INIT_FEEDBACK

from ..ast_utils import (
    build_assign,
    node_owned_name,
    parse_expr,
    to_var_name,
)
from ..context import CodeGenContext
from ..error_flow import error_occurred
from ..fragment import CodeFragment
from ..type_default import default_if_unset, state_seed, type_default
from . import feedback, timed, while_indexing
from .ops._numeric import is_float
from .ops._rounding import saturating_round


def _when_condition(
    tunnel: Tunnel, write: ast.stmt, ctx: CodeGenContext, node: LoopNode
) -> ast.stmt:
    """An output tunnel's per-iteration write. A Conditional tunnel takes the
    iteration's value only when its condition terminal is True, so its write
    is wrapped in ``if <condition>:``."""
    if tunnel.condition_terminal_uid is None:
        return write
    condition = ctx.wired_input(tunnel.condition_terminal_uid, node)
    if condition is None:
        raise ConversionGap(
            "Conditional tunnel's condition terminal is not wired", node
        )
    return ast.If(test=parse_expr(condition), body=[write], orelse=[])


def _tunnel_is_input(outer_term_uid: str | None, term_by_id: dict) -> bool:
    """True iff this lpTun is an INPUT tunnel — decided by its OUTER terminal's
    direction, not by whether ``ctx.resolve`` finds a var. An OUTPUT tunnel's
    outer can also resolve (through the loop to the body value), so a
    resolve-truthiness test misclassifies the output accumulator as an input
    array — dropping its accumulation and leaking it into the loop bound."""
    t = term_by_id.get(outer_term_uid)
    return t is not None and t.direction == "input"


def generate(node: LoopNode, ctx: CodeGenContext) -> CodeFragment:
    """Generate code for a loop structure."""
    loop_type = node.loop_type
    timed_plan = timed.plan(node, ctx) if loop_type is LoopKind.TIMED else None
    tunnels = ctx.tunnels(node)
    inner_nodes = ctx.child_nodes(node)

    pre_loop_stmts: list[ast.stmt] = []
    bindings: dict[str, str] = {}

    # Create child context for loop interior (increment depth for nested loops)
    inner_ctx = ctx.child(increment_loop_depth=True)

    # Track shift register variable names for update statements
    shift_reg_vars: dict[str, str] = {}  # lSR outer_terminal -> var_name
    # (global_name, lsr_outer_term, fallback_shift_var) for uninitialized
    # SRs -- written back to the module global after the loop so the next
    # VI call sees them. The final value used is looked up after step 5
    # (falls back to fallback_shift_var if the paired rSR never got a
    # binding, i.e. the SR is truly never written to).
    uninitialized_sr_writebacks: list[tuple[str, str, str]] = []

    # Terminal lookup for uninitialized shift registers: the outer tunnel
    # terminal carries its own lv_type (from the connector-pane XML) even
    # when nothing is wired in, so we don't need to trace data flow to
    # find a default value.
    term_by_id = {t.id: t for t in node.terminals}

    # 1. Process INPUT tunnels (lSR, lpTun)
    for tunnel in tunnels:
        tunnel_type = tunnel.tunnel_type
        outer_term = tunnel.outer_terminal_uid
        inner_term = tunnel.inner_terminal_uid

        if not outer_term or not inner_term:
            continue

        if tunnel_type == "lSR":
            # Shift register: init variable from outer, bind inner. A wired
            # ``None`` (a No Error constant) is a start value like any other.
            outer_var = ctx.resolve(outer_term, allow_none=True)
            if outer_var:
                shift_var = _unique_shift_var_name(_make_var_name(tunnel, ctx), ctx)
                pre_loop_stmts.append(build_assign(shift_var, parse_expr(outer_var)))
                inner_ctx.bind(inner_term, shift_var)
                shift_reg_vars[outer_term] = shift_var
                # An array-typed shift register carries an array; track it so the
                # module pass writes operators as comprehensions over it (e.g. an
                # element-wise Add of the accumulator to a per-iteration array,
                # inlined past the per-node hook -- MD5's block-state update).
                _sr_t = term_by_id.get(outer_term)
                if (
                    _sr_t is not None
                    and _sr_t.lv_type is not None
                    and _sr_t.lv_type.kind == LVTypeKind.ARRAY
                ):
                    ctx.array_vars[shift_var] = _sr_t.lv_type.dimensions or 1
            else:
                # Uninitialized shift register: nothing wired into the
                # left terminal from outside the loop. In LabVIEW this is
                # the LV2/functional-global idiom -- the value PERSISTS
                # ACROSS CALLS to the VI. Lower to a module-level global,
                # seeded to the SR's type default, that this call site
                # reads at loop entry and writes back after the loop.
                global_name = node_owned_name(
                    "_lv_state", ctx.function_name, outer_term
                )
                sr_lv_type = None
                outer_sr_term = term_by_id.get(outer_term)
                inner_sr_term = term_by_id.get(inner_term)
                if outer_sr_term is not None:
                    sr_lv_type = outer_sr_term.lv_type
                elif inner_sr_term is not None:
                    sr_lv_type = inner_sr_term.lv_type
                ctx.add_state_global(
                    global_name,
                    state_seed(sr_lv_type),
                    owner=outer_term,
                    holder="an uninitialized shift register",
                )

                shift_var = _unique_shift_var_name(_make_var_name(tunnel, ctx), ctx)
                pre_loop_stmts.append(ast.Global(names=[global_name]))
                pre_loop_stmts.extend(
                    default_if_unset(
                        global_name,
                        sr_lv_type,
                        ctx,
                        f"the shift register {global_name}",
                    )
                )
                pre_loop_stmts.append(
                    build_assign(shift_var, ast.Name(id=global_name, ctx=ast.Load()))
                )
                inner_ctx.bind(inner_term, shift_var)
                shift_reg_vars[outer_term] = shift_var
                # Resolved to the paired rSR's FINAL bound variable once
                # step 5 runs (falls back to shift_var, unmodified, if
                # this SR is never written to -- see step 5's docstring
                # for why the rSR update does not mutate shift_var itself).
                uninitialized_sr_writebacks.append((global_name, outer_term, shift_var))

        elif tunnel_type == TUNNEL_CLASS_INIT_FEEDBACK:
            # A Feedback Node's initializer moved onto this loop's border.
            outer_t = term_by_id.get(outer_term)
            pre_loop_stmts.extend(
                feedback.bind_loop_initializer(
                    tunnel,
                    type_default(ctx, outer_t.lv_type if outer_t else None),
                    ctx,
                    inner_ctx,
                )
            )

        elif tunnel_type == "lpTun" and _tunnel_is_input(outer_term, term_by_id):
            # INPUT tunnel (outer terminal direction is "input"): its outer has a
            # source feeding the loop. Classify by DIRECTION, not by whether
            # resolve() finds a var — an OUTPUT tunnel's outer can also resolve
            # (through the loop to the body value), which would misclassify the
            # accumulator as an input array and drop its accumulation.
            outer_var = ctx.resolve(outer_term)
            if outer_var:
                # While loops: pass the whole value through
                # For loops: defer binding until we know enumerate vs range
                if loop_type != "forLoop":
                    inner_ctx.bind(inner_term, outer_var)
                # For forLoop lpTun, binding happens after we determine loop style

    # 2. Process OUTPUT tunnels - set up accumulators for lpTun (For loops)
    # lMax is ALWAYS the N terminal (iteration count) -- corpus-verified
    # (lMax count == loopLimitDCO count). It is never an auto-indexed
    # accumulator; the real indexing/accumulator output is an lpTun tunnel
    # (handled below).
    #
    # For For loops, lpTun OUTPUT tunnels are auto-indexed by default
    # (they accumulate into arrays, not just return last value)
    accum_tunnels: list[tuple[Tunnel, str]] = []  # (tunnel, accum_var) — indexed
    # (tunnel, var) for indexing-DISABLED output tunnels: the loop's LAST-value
    # output, a scalar assigned each iteration rather than accumulated.
    lastval_tunnels: list[tuple[Tunnel, str]] = []
    n_terminal_var: str | None = None  # For loop count

    for tunnel in tunnels:
        tunnel_type = tunnel.tunnel_type
        outer_term = tunnel.outer_terminal_uid
        inner_term = tunnel.inner_terminal_uid

        if not outer_term or not inner_term:
            continue

        if tunnel_type == "lMax":
            # N terminal: try to get count from outer terminal
            outer_var = ctx.resolve(outer_term)
            if outer_var:
                # Check if array type - use len(), otherwise direct
                lv_type = _get_terminal_type(outer_term, ctx)
                if lv_type and lv_type.kind == LVTypeKind.ARRAY:
                    n_terminal_var = f"len({outer_var})"
                elif is_float(_wired_type(outer_term, ctx) or lv_type):
                    # The wire feeding N (the loop's own terminal is I32) is a
                    # floating-point number: it converts to the I32 count as To
                    # Long Integer converts it (ops/_rounding.py): rounded to the
                    # nearest, ties to even (NI, "Integers": "the VI rounds to the
                    # nearest even integer"), and a value outside I32, infinity
                    # too, is its nearest end (NI, "Numeric Conversion": "LabVIEW
                    # coerces out-of-range values to the minimum or maximum value
                    # of the integer"); a count below zero runs no iteration.
                    n_terminal_var = saturating_round(outer_var, 32, True)
                else:
                    # Integer or unknown - use directly
                    n_terminal_var = outer_var

        elif tunnel_type == "lpTun" and not _tunnel_is_input(outer_term, term_by_id):
            # A loop's lpTun OUTPUT tunnel (outer terminal direction is
            # "output"). Its mode decides the shape:
            # - INDEXING (default): auto-indexed into an array (accumulate).
            # - LAST_VALUE (indexing disabled): the LAST-iteration value, a
            #   scalar; assigned each pass, seeded to the type default so a
            #   0-iteration loop -- or a Conditional tunnel whose condition is
            #   never True -- yields the default. A While loop's body always
            #   runs at least once, so its plain last value is just the body
            #   value, bound after the loop (step 7).
            if tunnel.mode == TunnelMode.LAST_VALUE:
                if loop_type != "forLoop" and not tunnel.conditional:
                    continue
                # Disambiguate the generic fallback name ("value") so two
                # last-value tunnels in one VI don't collapse to one var and
                # clobber each other (mirrors the shift-register handling).
                last_var = _unique_shift_var_name(_make_var_name(tunnel, ctx), ctx)
                # Reserve it NOW: a second last-value tunnel on THIS loop is
                # bound only locally (not yet on the graph), so the next
                # _unique_shift_var_name must see this name to avoid reusing
                # it (both would clobber into one variable otherwise).
                ctx._allocated_vars.add(last_var)
                outer_sr_term = term_by_id.get(outer_term)
                seed = type_default(
                    ctx, outer_sr_term.lv_type if outer_sr_term else None
                )
                pre_loop_stmts.append(build_assign(last_var, seed))
                lastval_tunnels.append((tunnel, last_var))
                bindings[outer_term] = last_var
            else:
                # Auto-indexed accumulator — pluralized name to avoid
                # conflict with the inner (singular) iteration variable, made
                # unique and reserved like a last-value tunnel's so a loop
                # nested in this one can't reuse (and reset) it.
                accum_var = _unique_shift_var_name(
                    _pluralize(_make_var_name(tunnel, ctx)), ctx
                )
                ctx._allocated_vars.add(accum_var)
                pre_loop_stmts.append(
                    build_assign(accum_var, ast.List(elts=[], ctx=ast.Load()))
                )
                accum_tunnels.append((tunnel, accum_var))
                bindings[outer_term] = accum_var

    # Input auto-index arrays for a For loop, classified ONCE here (step 3) and
    # reused by _build_for_loop for the loop structure — so the inner-terminal
    # binding and the loop's iteration form can never disagree (a divergence
    # here is what let an OUTPUT accumulator leak into the range()). Each entry
    # is (outer_var, inner_terminal_uid).
    for_input_arrays: list[tuple[str, str]] = []

    # 3. For forLoops: bind lpTun inner terminals based on loop style
    #    Must happen BEFORE generating inner statements
    if loop_type == "forLoop":
        # Separate lpTun inputs into arrays and scalars
        # (outer_var, inner_term, outer_term)
        lpTun_array_inputs: list[tuple[str, str, str]] = []
        lpTun_scalar_inputs: list[tuple[str, str]] = []  # (outer_var, inner_term)
        # Each literal source already assigned, and the local it is in.
        materialized: dict[str, str] = {}

        for tunnel in tunnels:
            if tunnel.tunnel_type == "lpTun" and _tunnel_is_input(
                tunnel.outer_terminal_uid, term_by_id
            ):
                outer_var = ctx.resolve(tunnel.outer_terminal_uid)
                # A literal source (e.g. a list/array constant) can't be iterated
                # or indexed by a bare value-derived name, so materialize it into
                # a real local before the loop instead of leaving it undefined.
                if outer_var and not outer_var.isidentifier():
                    literal = outer_var
                    if literal not in materialized:
                        materialized[literal] = ctx.make_output_var(
                            _literal_local_name(tunnel.outer_terminal_uid, ctx),
                            node.id,
                        )
                        pre_loop_stmts.append(
                            build_assign(materialized[literal], parse_expr(literal))
                        )
                    outer_var = materialized[literal]
                if outer_var and tunnel.inner_terminal_uid:
                    outer_term = tunnel.outer_terminal_uid
                    inner_term = tunnel.inner_terminal_uid
                    lv_type = _get_terminal_type(outer_term, ctx)
                    # Treat as array if type is array OR unknown (backward compat)
                    # Only treat as scalar if type is known and NOT an array
                    is_array = lv_type is None or lv_type.kind == LVTypeKind.ARRAY
                    # A PASSTHROUGH input tunnel (LabVIEW "Disable Indexing")
                    # passes the WHOLE value each iteration even when it's an
                    # array — so it's a scalar pass-through, not auto-indexed.
                    if tunnel.mode == TunnelMode.PASSTHROUGH:
                        lpTun_scalar_inputs.append((outer_var, inner_term))
                    elif is_array:
                        lpTun_array_inputs.append((outer_var, inner_term, outer_term))
                    else:
                        # Known scalar type: pass through directly (no indexing)
                        lpTun_scalar_inputs.append((outer_var, inner_term))

        # Single source of truth for the loop's input arrays: _build_for_loop
        # reuses exactly this set (never re-scans the tunnels), so the iteration
        # form matches the bindings emitted just below.
        for_input_arrays = [
            (outer_var, inner) for outer_var, inner, _ in lpTun_array_inputs
        ]

        # The count terminal read inside the loop is the number of iterations:
        # the wired count, or the shortest auto-indexed array. Its edge to its
        # own outer terminal is the tunnel, not a read.
        count_inners = [
            t.inner_terminal_uid
            for t in tunnels
            if t.tunnel_type == "lMax"
            and t.inner_terminal_uid
            and any(
                d.dest_terminal != t.outer_terminal_uid
                for d in ctx.get_destinations(t.inner_terminal_uid)
            )
        ]
        count_parts = [f"len({array})" for array, _ in for_input_arrays]
        if n_terminal_var:
            count_parts.append(n_terminal_var)
        if count_inners and count_parts:
            count_var = ctx.make_output_var("count", node.id)
            count_expr = (
                count_parts[0]
                if len(count_parts) == 1
                else f"min({', '.join(count_parts)})"
            )
            pre_loop_stmts.append(build_assign(count_var, parse_expr(count_expr)))
            for inner in count_inners:
                inner_ctx.bind(inner, count_var)

        # Bind scalar inputs directly - same value each iteration
        for outer_var, inner_term in lpTun_scalar_inputs:
            inner_ctx.bind(inner_term, outer_var)

        # Decide: enumerate (single array, no N) vs indexed access for arrays
        depth = ctx.loop_depth
        idx_var = "ijklmn"[depth] if depth < 6 else f"idx_{depth}"

        # The loop's iteration terminal (``node.iteration_terminal``, the LabVIEW
        # `i` counter) is the Python loop index. Bind it so code inside
        # the body reads `i`, not the terminal's default 0. Both the enumerate and
        # the range(...) forms emit `idx_var` as the loop variable.
        iter_term = node.iteration_terminal_of()
        if iter_term is not None:
            inner_ctx.bind(iter_term.id, idx_var)

        if len(lpTun_array_inputs) == 1 and not n_terminal_var:
            # Single array, no N terminal: use enumerate, bind to singular form
            outer_var, inner_term, _ = lpTun_array_inputs[0]
            item_var = _singularize(outer_var, inner_ctx)
            inner_ctx.bind(inner_term, item_var)
        else:
            # Multiple arrays or N terminal: use indexed access
            for outer_var, inner_term, _ in lpTun_array_inputs:
                inner_ctx.bind(inner_term, f"{outer_var}[{idx_var}]")

    # A While Loop's iteration terminal counts from 0; Python has no counter in
    # `while True`, so a wired one is a local that starts at 0 and steps at the
    # end of each iteration. An auto-indexing input tunnel reads the element of
    # that counter too (``while_indexing``).
    while_counter: str | None = None
    element_stmts: list[ast.stmt] = []
    if loop_type is not LoopKind.FOR:
        iter_term = node.iteration_terminal_of()
        indexed = while_indexing.indexing_inputs(
            tunnels, {t.id for t in node.terminals if t.direction == "input"}
        )
        counted = iter_term is not None and ctx.is_wired(iter_term.id)
        if counted or indexed:
            depth = ctx.loop_depth
            while_counter = "ijklmn"[depth] if depth < 6 else f"idx_{depth}"
            pre_loop_stmts.append(build_assign(while_counter, ast.Constant(value=0)))
            if counted and iter_term is not None:
                inner_ctx.bind(iter_term.id, while_counter)
            element_stmts = while_indexing.bind_elements(
                indexed, term_by_id, while_counter, ctx, inner_ctx, node.id
            )

    # A Timed Loop's clock and the readings of its Left Data Node.
    timed_code = (
        timed.start_loop(timed_plan, ctx, inner_ctx) if timed_plan is not None else None
    )
    if timed_code is not None:
        pre_loop_stmts.extend(timed_code.before)

    # 4. Generate inner node code
    inner_stmts = [
        *(timed_code.start_of_iteration if timed_code is not None else []),
        *element_stmts,
        *inner_ctx.generate_body(inner_nodes, (node.id, None)),
    ]

    # 4. Add output-tunnel writes at end of loop body: append for indexed
    # accumulators, plain assignment for last-value (indexing-disabled) tunnels.
    for tunnel, accum_var in accum_tunnels:
        inner_term = tunnel.inner_terminal_uid
        inner_val = inner_ctx.resolve(inner_term, allow_none=True)
        if inner_val and inner_val != accum_var:
            append = ast.Expr(
                value=ast.Call(
                    func=ast.Attribute(
                        value=ast.Name(id=accum_var, ctx=ast.Load()),
                        # A concatenating tunnel joins each iteration's array
                        # into one array of the same dimension.
                        attr=(
                            "extend"
                            if tunnel.mode == TunnelMode.CONCATENATING
                            else "append"
                        ),
                        ctx=ast.Load(),
                    ),
                    args=[parse_expr(inner_val)],
                    keywords=[],
                )
            )
            inner_stmts.append(_when_condition(tunnel, append, inner_ctx, node))

    for tunnel, last_var in lastval_tunnels:
        inner_val = inner_ctx.resolve(tunnel.inner_terminal_uid, allow_none=True)
        if inner_val and inner_val != last_var:
            assign = build_assign(last_var, parse_expr(inner_val))
            inner_stmts.append(_when_condition(tunnel, assign, inner_ctx, node))

    # 5. Handle shift register updates (rSR) at end of loop body
    #
    # Pair each rSR with its lSR by ORDER of appearance (first lSR <-> first
    # rSR, second <-> second, ...): the graph-based tunnel reconstruction
    # (graph/operations.py::_tunnels_from_terminals) never populates
    # Tunnel.paired_terminal_uid -- only the legacy parser path
    # (parser/nodes/loop.py::_pair_shift_registers) does, using this exact
    # same positional heuristic (LabVIEW lists shift-register tunnels in
    # matching left/right order). Without this, rSR-to-lSR correlation was
    # silently unreachable and the update statement below never fired for
    # ANY shift register (init'd or not) -- a real value written into rSR
    # would just sit in its own freshly-named variable, never written back
    # into the lSR's local, so the next loop *iteration* (not call) would
    # keep reading the stale initial value.
    rsr_to_lsr_outer = {
        rsr.outer_terminal_uid: lsr.outer_terminal_uid
        for lsr, rsr in pair_by_position(
            [t for t in tunnels if t.tunnel_type == "lSR"],
            [t for t in tunnels if t.tunnel_type == "rSR"],
        )
        if rsr is not None
    }

    # Feedback writes (lSR local <- rSR's new value) are emitted AFTER every
    # updated_var assignment, so cross-register reads in the same iteration
    # still see the previous values -- LabVIEW updates all shift registers
    # together at the iteration boundary.
    sr_feedbacks: list[tuple[str, str]] = []  # (lsr_var, updated_var)
    for tunnel in tunnels:
        tunnel_type = tunnel.tunnel_type
        outer_term = tunnel.outer_terminal_uid
        inner_term = tunnel.inner_terminal_uid

        if tunnel_type != "rSR" or not outer_term or not inner_term:
            continue

        # Find paired lSR to get the shift variable name
        rsr_shift_var: str | None = None
        lsr_outer = rsr_to_lsr_outer.get(outer_term)
        if lsr_outer and lsr_outer in shift_reg_vars:
            rsr_shift_var = shift_reg_vars[lsr_outer]

        if rsr_shift_var:
            inner_val = inner_ctx.resolve(inner_term, allow_none=True)
            if inner_val and inner_val != rsr_shift_var:
                # Write the new value into a DISTINCT variable rather than
                # mutating rsr_shift_var (the lSR-bound local) in place. It is
                # local to the body (readers after the loop read rsr_shift_var),
                # so it is never named from what the right side feeds: that
                # name can be rsr_shift_var's own.
                updated_var = ctx.make_output_var(f"{rsr_shift_var}_updated", node.id)
                inner_stmts.append(build_assign(updated_var, parse_expr(inner_val)))
                # Every shift register carries: the value wired to the right
                # side becomes the left side for the NEXT iteration, initialized
                # or not (an uninitialized one starts from the module global).
                sr_feedbacks.append((rsr_shift_var, updated_var))
                # A post-loop reader (and the module-global writeback of an
                # uninitialized register) reads the loop-carried variable --
                # the entry value when the loop runs 0 times, the last fed-back
                # value otherwise -- NOT the body-local updated_var, which is
                # unbound if the body never executes.
                bindings[outer_term] = rsr_shift_var
            else:
                bindings[outer_term] = rsr_shift_var

    feedback_stmts = [
        build_assign(lsr_var, ast.Name(id=updated_var, ctx=ast.Load()))
        for lsr_var, updated_var in sr_feedbacks
    ]
    inner_stmts.extend(feedback_stmts)

    # Resolve uninitialized-SR writebacks now that step 5 has run: use the
    # paired rSR's final bound value (the fresh "updated" variable above)
    # if one exists, else fall back to the unmodified seed (the SR is
    # never written to -- persists the same value forever).
    lsr_to_rsr_outer = {v: k for k, v in rsr_to_lsr_outer.items()}
    resolved_sr_writebacks: list[tuple[str, str]] = []
    for global_name, lsr_outer_term, fallback_var in uninitialized_sr_writebacks:
        rsr_outer_term = lsr_to_rsr_outer.get(lsr_outer_term)
        final_var = (
            bindings.get(rsr_outer_term, fallback_var)
            if rsr_outer_term
            else fallback_var
        )
        resolved_sr_writebacks.append((global_name, final_var))

    # 6. Build the loop
    stop_condition_var: str | None = None
    loop_ast: ast.While | ast.For
    if loop_type is not LoopKind.FOR:
        if timed_plan is not None and timed_code is not None:
            timed.end_loop(timed_plan, timed_code, inner_ctx)
        loop_ast, stop_condition_var = _build_while_loop(
            node, inner_stmts, inner_ctx, timed_code
        )
        if while_counter is not None:
            loop_ast.body.append(_count_iteration(while_counter))
    else:
        loop_ast = _build_for_loop(
            node, inner_stmts, inner_ctx, n_terminal_var, for_input_arrays
        )

    # 7. Handle lpTun outputs (last value)
    for tunnel in tunnels:
        tunnel_type = tunnel.tunnel_type
        outer_term = tunnel.outer_terminal_uid
        inner_term = tunnel.inner_terminal_uid

        if tunnel_type != "lpTun" or not outer_term or not inner_term:
            continue

        # Only if not already bound (it might be an input tunnel)
        if outer_term not in bindings:
            inner_val = inner_ctx.resolve(inner_term)
            if (
                inner_val
                and feedback_stmts
                and _reads_shift_variable(inner_val, shift_reg_vars)
            ):
                # The tunnel's value is computed from a shift register's left
                # side, so it is the value of the LAST iteration (before that
                # iteration's update). The feedback at the end of the body
                # overwrites the shift variable, so evaluate it into its own
                # variable just before the feedback, seeded with the tunnel's
                # type default for a For Loop that runs zero times.
                captured = ctx.make_output_var(
                    f"{inner_val}_iter", node.id, terminal_id=outer_term
                )
                outer_t = term_by_id.get(outer_term)
                pre_loop_stmts.append(
                    build_assign(
                        captured,
                        type_default(ctx, outer_t.lv_type if outer_t else None),
                    )
                )
                capture = build_assign(captured, parse_expr(inner_val))
                at = next(
                    (
                        i
                        for i, stmt in enumerate(loop_ast.body)
                        if any(stmt is f for f in feedback_stmts)
                    ),
                    0,
                )
                loop_ast.body.insert(at, capture)
                bindings[outer_term] = captured
            elif inner_val:
                bindings[outer_term] = inner_val

    # Add initialization for while loop stop condition
    # (condition is computed inside loop, so we init it before: False, or no
    # error for an error wire)
    # Skip if the variable is already a function parameter or if the
    # resolved value is an expression or a constant such as True (not a valid
    # assignment target)
    if stop_condition_var:
        param_names = ctx.parameter_var_names()
        is_identifier = stop_condition_var.isidentifier() and not keyword.iskeyword(
            stop_condition_var
        )
        if is_identifier and stop_condition_var not in param_names:
            fed_by_error = node.stop_condition_terminal is not None and (
                _fed_by_error(node.stop_condition_terminal, ctx)
            )
            pre_loop_stmts.append(
                build_assign(
                    stop_condition_var,
                    ast.Constant(value=None if fed_by_error else False),
                )
            )

    # Write uninitialized-SR locals back to their module globals so the
    # persisted value is visible on the VI's next call.
    writeback_stmts: list[ast.stmt] = [
        build_assign(global_name, ast.Name(id=final_var, ctx=ast.Load()))
        for global_name, final_var in resolved_sr_writebacks
    ]

    all_stmts = pre_loop_stmts + [loop_ast] + writeback_stmts
    fragment = CodeFragment(
        statements=all_stmts,
        bindings=bindings,
        imports=inner_ctx.imports,
    )
    return (
        timed.finish(timed_plan, fragment, ctx) if timed_plan is not None else fragment
    )


def _reads_shift_variable(expr_text: str, shift_reg_vars: dict[str, str]) -> bool:
    """True if the expression reads one of the loop's shift variables."""
    shift_vars = set(shift_reg_vars.values())
    return any(
        isinstance(n, ast.Name) and n.id in shift_vars
        for n in ast.walk(parse_expr(expr_text))
    )


def _make_var_name(tunnel: Tunnel, ctx: CodeGenContext | None = None) -> str:
    """Generate a variable name from tunnel info.

    Priority:
    1. Use outer source terminal name (if available from context flow)
    2. Use downstream destination name (if source is unnamed)
    3. Semantic inference based on tunnel type and data type
    4. Fall back to generic names
    """
    outer = tunnel.outer_terminal_uid

    # Try to get name from the source feeding this tunnel
    if ctx:
        source_name = _get_source_terminal_name(outer, ctx)
        if source_name:
            return to_var_name(source_name)

        # Try downstream: where does this value ultimately go?
        dest_name = _get_dest_terminal_name(outer, ctx)
        if dest_name:
            return to_var_name(dest_name)

    # Semantic naming based on tunnel type
    if tunnel.tunnel_type == "lSR":
        # Shift registers: use semantic names based on common patterns
        # Try to infer from the data type or use generic names
        lv_type = _get_terminal_type(outer, ctx) if ctx else None
        if lv_type and lv_type.kind == LVTypeKind.ARRAY:
            return "collected"
        # A string- or numeric-specific name ("accumulated_str"/"counter") would
        # key on underlying_type, not kind -- kind is only ever an LVTypeKind
        # family value (never "string"/"int"/"float"), so those checks were dead.
        # That refinement isn't wired up; fall through to the generic name.
        return "state"

    # Fall back to generic tunnel name
    return "value"


def _unique_shift_var_name(base_name: str, ctx: CodeGenContext) -> str:
    """Disambiguate a shift-register variable name against ones already
    bound in this VI.

    _make_var_name() falls back to a generic name ("state", "counter", ...)
    whenever it has no naming hint -- a loop with TWO such shift registers
    (e.g. two independent uninitialized SRs, as in the OpenG "Periodic
    Trigger" idiom) would otherwise both get the SAME Python variable,
    silently clobbering one with the other's seed value. Mirrors
    _singularize()'s conflict-resolution pattern.
    """
    candidate = base_name
    suffix = 1
    while ctx.var_name_in_use(candidate):
        suffix += 1
        candidate = f"{base_name}_{suffix}"
    # Claimed: a node output bound inside the loop must not take the name of
    # the variable that carries the shift register.
    return ctx.claim_name(candidate)


def _pluralize(var_name: str) -> str:
    """Convert a variable name to plural form for accumulator naming.

    Examples:
        stripped_path -> stripped_paths
        name -> names
        entry -> entries
        box -> boxes

    This ensures accumulator variable names don't conflict with
    inner iteration variables derived from the same source.
    """
    base = var_name.lower()

    # If already plural-looking, add _list suffix
    if base.endswith("s") and not base.endswith("ss"):
        return f"{var_name}_list"

    # Common plural transformations
    if base.endswith("y") and len(base) > 1 and base[-2] not in "aeiou":
        return base[:-1] + "ies"  # entry -> entries
    if base.endswith(("s", "x", "ch", "sh")):
        return base + "es"  # box -> boxes
    return base + "s"  # name -> names


def _singularize(array_var: str, ctx: CodeGenContext) -> str:
    """Derive singular item name from array variable name.

    Examples:
        methods -> method
        items -> item
        values -> value
        data -> datum (or data_item)
        array -> element

    For nested loops with name conflicts, appends a number.
    """
    base = array_var.lower()

    # Common plural -> singular transformations
    if base.endswith("ies"):
        singular = base[:-3] + "y"  # entries -> entry
    elif base.endswith("ses") or base.endswith("xes") or base.endswith("ches"):
        singular = base[:-2]  # boxes -> box, matches -> match
    elif base.endswith("s") and len(base) > 1:
        singular = base[:-1]  # methods -> method
    elif base == "data":
        singular = "datum"
    elif base == "array":
        singular = "element"
    else:
        singular = base + "_item"

    # Check for conflicts with existing bindings
    candidate = singular
    suffix = 2
    while ctx.var_name_in_use(candidate):
        candidate = f"{singular}_{suffix}"
        suffix += 1

    return candidate


def _literal_local_name(terminal_uid: str, ctx: CodeGenContext) -> str:
    """The name of the local a literal source (a constant wired into a loop
    tunnel) is assigned to before the loop. Never its value: the constant's
    label, else the name of the terminal it flows to, pluralised, else a name
    from its type."""
    label = _constant_label(terminal_uid, ctx)
    if label and to_var_name(label):
        return to_var_name(label)
    dest = _get_dest_terminal_name(terminal_uid, ctx)
    if dest and to_var_name(dest):
        return _pluralize(to_var_name(dest))
    lv_type = _get_terminal_type(terminal_uid, ctx)
    return "items" if lv_type is None or lv_type.kind == LVTypeKind.ARRAY else "value"


def _constant_label(terminal_uid: str, ctx: CodeGenContext) -> str | None:
    """The label of the one constant wired to ``terminal_uid``, if any."""
    if ctx.graph is None:
        return None
    origins = ctx.graph.wire_origins(terminal_uid)
    if len(origins) != 1:
        return None
    node, _ = origins[0]
    return node.label if isinstance(node, ConstantNode) else None


def _get_source_terminal_name(terminal_uid: str, ctx: CodeGenContext) -> str | None:
    """Get the name of the source feeding a terminal.

    Traces back through data flow to find a named source (FP control, constant).
    """
    flow_info = ctx.get_source(terminal_uid)
    if not flow_info:
        return None

    if flow_info.src_parent_name:
        return flow_info.src_parent_name

    # Recurse to trace further back
    if flow_info.src_terminal and flow_info.src_terminal != terminal_uid:
        return _get_source_terminal_name(flow_info.src_terminal, ctx)

    return None


def _get_dest_terminal_name(
    terminal_uid: str, ctx: CodeGenContext, visited: set[str] | None = None
) -> str | None:
    """Get the name of a destination this terminal flows to.

    Traces forward through data flow to find a named destination:
    - FP indicator names
    - SubVI input names (from dest_parent_name in flow data)

    Used when source has no name (e.g., unnamed constant).

    Handles tunnel pass-through: when data flows to a tunnel inner terminal,
    traces through the tunnel outer's other destinations.
    """
    if visited is None:
        visited = set()
    if terminal_uid in visited:
        return None
    visited.add(terminal_uid)

    dest_list = ctx.get_destinations(terminal_uid)
    for dest_info in dest_list:
        # Check if it flows to a SubVI input - use SubVI name as hint
        if dest_info.dest_parent_kind == "vi" and dest_info.dest_parent_name:
            return dest_info.dest_parent_name

        # Recurse through tunnels/connections
        if dest_info.dest_terminal:
            found = _get_dest_terminal_name(dest_info.dest_terminal, ctx, visited)
            if found:
                return found

    # If no forward flow found, check source terminal's other destinations
    source = ctx.get_source(terminal_uid)
    if source:
        if source.src_terminal not in visited:
            found = _get_dest_terminal_name(source.src_terminal, ctx, visited)
            if found:
                return found

    return None


def _get_terminal_type(
    terminal_uid: str,
    ctx: CodeGenContext,
    visited: set[str] | None = None,
) -> LVType | None:
    """Get the LVType for a terminal by tracing back to its source.

    Traces through data flow to find the source FP terminal's lv_type.
    This allows us to distinguish scalar vs array inputs to loops.

    Args:
        terminal_uid: Terminal ID to look up type for
        ctx: Code generation context with vi_inputs and flow maps
        visited: Set of already visited terminals (for cycle detection)

    Returns:
        LVType if found, None otherwise
    """
    if visited is None:
        visited = set()
    if terminal_uid in visited:
        return None  # Cycle detection
    visited.add(terminal_uid)

    # Check if terminal is directly an FP input
    for inp in ctx.vi_inputs:
        if inp.id == terminal_uid:
            return inp.lv_type

    # Trace through data flow
    flow_info = ctx.get_source(terminal_uid)
    if flow_info:
        # Check if source parent is an FP input
        for inp in ctx.vi_inputs:
            if inp.id == flow_info.src_parent_id:
                return inp.lv_type

        # Recurse to trace further
        if flow_info.src_terminal and flow_info.src_terminal != terminal_uid:
            return _get_terminal_type(flow_info.src_terminal, ctx, visited)

    return None


def _wired_type(terminal_uid: str, ctx: CodeGenContext) -> LVType | None:
    """The type of the terminal that feeds ``terminal_uid`` (the wire's own
    type, before the loop's terminal converts it)."""
    source = ctx.get_source(terminal_uid)
    if source is None or ctx.graph is None:
        return None
    feeder = ctx.graph.get_terminal(source.src_terminal)
    return feeder.lv_type if feeder is not None else None


def _fed_by_error(stop_terminal: str, ctx: CodeGenContext) -> bool:
    """The loop's conditional terminal is wired to an error."""
    return ctx.graph is not None and ctx.graph.terminal_fed_by_error_cluster(
        stop_terminal
    )


def _stop_test(
    node: LoopNode, stop_terminal: str, value: str, ctx: CodeGenContext
) -> ast.expr:
    """The condition that ends the iteration, from ``value`` wired to the
    conditional terminal: the value itself, or that an error occurred when the
    wire is an error (a warning does not stop the loop); negated for Continue if
    True."""
    condition = error_occurred(value) if _fed_by_error(stop_terminal, ctx) else value
    cond_expr = parse_expr(condition)
    if node.stop_condition_inverted:
        cond_expr = ast.UnaryOp(op=ast.Not(), operand=cond_expr)
    return cond_expr


# A loop's iteration terminal stays at 2,147,483,647 once the count passes it (NI,
# "While Loop", "Timed Loop").
_MAX_ITERATION = "2**31 - 1"


def _count_iteration(counter: str) -> ast.stmt:
    """The statement that steps the iteration counter ``counter`` at the end of an
    iteration, held at the largest I32."""
    return build_assign(counter, parse_expr(f"min({counter} + 1, {_MAX_ITERATION})"))


def _build_while_loop(
    node: LoopNode,
    body: list[ast.stmt],
    ctx: CodeGenContext,
    timed_code: timed.LoopCode | None = None,
) -> tuple[ast.While, str | None]:
    """Build a while loop AST node.

    LabVIEW while loops have do-while semantics: the body ALWAYS runs at
    least once, then the stop condition is tested at the END of each
    iteration. We model this directly with Python's do-while idiom:

        while True:
            <body>
            if <stop_expr>:
                break

    The conditional terminal also has a polarity that LabVIEW lets the user
    toggle (right-click "Stop if True" vs "Continue if True"):
    - Stop-if-True (default, ``stop_condition_inverted`` False): break when
      the resolved condition is True -> ``if cond: break``.
    - Continue-if-True (``stop_condition_inverted`` True): the loop keeps
      running while the condition is True, so it breaks when the condition
      is False -> ``if not cond: break``.

    A Timed Loop adds its end-of-iteration code before the stop test and its pacing
    after it, and with no stop condition wired it runs until an error ends it.

    Returns:
        Tuple of (While AST node, stop condition variable name or None)
    """
    # Ensure non-empty body
    if not body:
        body = [ast.Pass()]
    end = timed_code.end_of_iteration if timed_code is not None else []
    pacing = timed_code.after_stop_test if timed_code is not None else []

    # Get stop condition from the lTst terminal
    stop_terminal = node.stop_condition_terminal

    if stop_terminal:
        # Resolve the stop condition variable from the loop body
        # The cpdArith or other operation computes this inside the loop
        stop_condition = ctx.wired_input(stop_terminal, node)
        if stop_condition:
            body = [
                *body,
                *end,
                ast.If(
                    test=_stop_test(node, stop_terminal, stop_condition, ctx),
                    body=[ast.Break()],
                    orelse=[],
                ),
                *pacing,
            ]
            return ast.While(
                test=ast.Constant(value=True),
                body=body,
                orelse=[],
            ), stop_condition

    if timed_code is not None:
        return ast.While(
            test=ast.Constant(value=True), body=[*body, *end, *pacing], orelse=[]
        ), None

    # Fallback: no stop condition found, use break to prevent infinite loop.
    # Do-while with no condition still runs the body exactly once.
    body = [*body, ast.Break()]
    return ast.While(
        test=ast.Constant(value=True),
        body=body,
        orelse=[],
    ), None


def _build_for_loop(
    node: LoopNode,
    body: list[ast.stmt],
    ctx: CodeGenContext,
    n_terminal_var: str | None,
    input_arrays: list[tuple[str, str]],
) -> ast.For:
    """Build a for loop AST node.

    For loops can iterate:
    1. Over a range (N terminal via lMax input)
    2. Over array elements (autoindexing via lpTun input)

    LabVIEW behavior with multiple auto-indexing inputs:
    - Iterates min(len(arr1), len(arr2), ..., N) times
    - Each array is accessed by index

    Args:
        n_terminal_var: Explicit count source (e.g., count or "len(array)")
    """
    # Ensure non-empty body
    if not body:
        body = [ast.Pass()]

    # A For loop may carry an OPTIONAL conditional terminal (LabVIEW 2012+:
    # "For Loop with conditional terminal") — the same lTst stop as a while
    # loop, tested at the END of each iteration. If present, append the guarded
    # break so the loop can exit before N (Stop-if-True -> ``if cond: break``,
    # Continue-if-True -> ``if not cond: break``), mirroring _build_while_loop.
    # Placed AFTER the body's auto-indexed accumulator appends, so the stopping
    # iteration still contributes its output — LabVIEW stops after it completes.
    stop_terminal = node.stop_condition_terminal
    if stop_terminal:
        stop_condition = ctx.wired_input(stop_terminal, node)
        if stop_condition:
            cond_expr = _stop_test(node, stop_terminal, stop_condition, ctx)
            body = [*body, ast.If(test=cond_expr, body=[ast.Break()], orelse=[])]

    # Auto-indexing input arrays, classified once by generate() (step 3) and
    # passed in — NOT re-scanned here, so this iteration form always matches the
    # inner-terminal bindings that step 3 already emitted.
    autoindex_arrays = input_arrays

    # Get index variable for this loop depth (i, j, k, ...)
    # Use depth-1 because ctx was already incremented for loop interior
    depth = max(0, ctx.loop_depth - 1)
    idx_var = "ijklmn"[depth] if depth < 6 else f"idx_{depth}"

    # Single array, no N terminal: use enumerate for both index and item
    # Note: inner terminal already bound in generate()
    if len(autoindex_arrays) == 1 and not n_terminal_var:
        array_var, inner_term = autoindex_arrays[0]
        # Get item_var from binding (set in generate())
        item_var = ctx.resolve(inner_term) or "item"
        return ast.For(
            target=ast.Tuple(
                elts=[
                    ast.Name(id=idx_var, ctx=ast.Store()),
                    ast.Name(id=item_var, ctx=ast.Store()),
                ],
                ctx=ast.Store(),
            ),
            iter=ast.Call(
                func=ast.Name(id="enumerate", ctx=ast.Load()),
                args=[ast.Name(id=array_var, ctx=ast.Load())],
                keywords=[],
            ),
            body=body,
            orelse=[],
        )

    # Multiple arrays or N terminal: use indexed access with min()
    if autoindex_arrays or n_terminal_var:
        # Build min() arguments: len(arr1), len(arr2), ..., N
        min_args: list[ast.expr] = []

        for array_var, inner_term in autoindex_arrays:
            # Add len(array) to min args
            # Note: inner terminal already bound to array[idx] in generate()
            min_args.append(
                ast.Call(
                    func=ast.Name(id="len", ctx=ast.Load()),
                    args=[parse_expr(array_var)],
                    keywords=[],
                )
            )

        if n_terminal_var:
            min_args.append(parse_expr(n_terminal_var))

        # Build range argument
        if len(min_args) == 1:
            range_arg = min_args[0]
        else:
            range_arg = ast.Call(
                func=ast.Name(id="min", ctx=ast.Load()),
                args=min_args,
                keywords=[],
            )

        return ast.For(
            target=ast.Name(id=idx_var, ctx=ast.Store()),
            iter=ast.Call(
                func=ast.Name(id="range", ctx=ast.Load()),
                args=[range_arg],
                keywords=[],
            ),
            body=body,
            orelse=[],
        )

    # Absolute fallback
    return ast.For(
        target=ast.Name(id=idx_var, ctx=ast.Store()),
        iter=ast.Call(
            func=ast.Name(id="range", ctx=ast.Load()),
            args=[ast.Constant(value=10)],
            keywords=[],
        ),
        body=body,
        orelse=[],
    )


# Comparison operator inversions for cleaner negation
_INVERT_CMPOP: dict[type, type] = {
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.Lt: ast.GtE,
    ast.LtE: ast.Gt,
    ast.Gt: ast.LtE,
    ast.GtE: ast.Lt,
}


def _negate_condition(expr: ast.expr) -> ast.expr:
    """Negate a condition expression, simplifying where possible.

    Produces cleaner Python by:
    - Unwrapping double negation: not (not x) -> x
    - Inverting comparisons: not (x < y) -> x >= y
    - Applying De Morgan's law: not (a and b) -> (not a) or (not b)

    Args:
        expr: AST expression to negate

    Returns:
        Negated expression, simplified where possible
    """
    # Double negation: not (not x) -> x
    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
        return expr.operand

    # Invert comparison: not (x < y) -> x >= y
    if isinstance(expr, ast.Compare) and len(expr.ops) == 1:
        op_type = type(expr.ops[0])
        if op_type in _INVERT_CMPOP:
            return ast.Compare(
                left=expr.left,
                ops=[_INVERT_CMPOP[op_type]()],
                comparators=expr.comparators,
            )

    # Default: wrap in not
    return ast.UnaryOp(op=ast.Not(), operand=expr)
