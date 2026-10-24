"""VI Server nodes: Open VI Reference, Close Reference, Call By Reference,
Start Asynchronous Call and Wait On Asynchronous Call.

A VI reference is the generated function of the VI (see
``lvkit.runtime.vi_server``). A static VI reference is that function imported at
the top of the module; Open VI Reference finds it by path or name at run time.

The nodes that call through a reference share one terminal layout. Frame
terminals have a negative index: the VI reference in (-1) and out (-2), then
error in (-3) and out (-4). The terminals from index 0 up mirror the connector pane of
the VI that is called: a slot with a type is a terminal of that connector pane
and a slot of type Void is not used. The call hands the
runtime each wired input under the index of its terminal and takes each output
back under the index of its terminal; which parameter and which result item an
index is comes from the called VI (``codegen/vi_registry.py``).
"""

from __future__ import annotations

import ast
from enum import Enum

from lvkit.graph.models import AnyGraphNode, PrimitiveNode, VINode
from lvkit.models import Terminal

from ..ast_utils import build_assign, parse_expr, to_function_name
from ..context import CodeGenContext
from ..errors import CodeGenError
from ..fragment import CodeFragment

OPEN_VI_REFERENCE_PRIM_ID = 8010
CLOSE_REFERENCE_PRIM_ID = 8011

_VI_SERVER_IMPORT = "from lvkit.runtime import vi_server as _vi_server"

# Frame terminals of the nodes that call through a reference.
_REFERENCE_IN = -1
_REFERENCE_OUT = -2

# Open VI Reference terminals (data/primitives/application-control.json).
_OPTIONS = 9
_VI_PATH = 10
_VI_REFERENCE = 3


class ReferenceCall(str, Enum):
    """The node a VI reference is called through, by the title the node carries
    on the diagram."""

    CALL = "Call By Reference"
    START = "Start Asynchronous Call"
    WAIT = "Wait On Asynchronous Call"

    @classmethod
    def of(cls, node: VINode) -> ReferenceCall:
        try:
            return cls(node.label)
        except ValueError:
            return cls.CALL


def _frame_terminal(
    node: AnyGraphNode, ctx: CodeGenContext, index: int
) -> Terminal | None:
    """The frame terminal at ``index`` (-1 the VI reference in, -2 the VI
    reference out; error in and out follow)."""
    return next((t for t in ctx.enriched_terminals(node) if t.index == index), None)


def _slots(node: AnyGraphNode, ctx: CodeGenContext, direction: str) -> list[Terminal]:
    """The terminals of the called VI's connector pane, in connector-pane order:
    the typed slots that are not error clusters (an error is an exception)."""
    return sorted(
        (
            t
            for t in ctx.enriched_terminals(node)
            if t.direction == direction
            and t.index is not None
            and t.index >= 0
            and not t.is_error_cluster
            and t.lv_type is not None
            and t.lv_type.underlying_type != "Void"
        ),
        key=lambda t: t.index,
    )


def _reference(node: VINode, ctx: CodeGenContext) -> str:
    """The Python expression of the VI reference wired to the node."""
    term = _frame_terminal(node, ctx, _REFERENCE_IN)
    value = ctx.resolve(term.id) if term is not None else None
    if value:
        return value
    name = node.name or "Call By Reference"
    if term is not None and ctx.is_wired(term.id):
        raise CodeGenError(
            f"'{name}' has no value on its VI reference input: it is wired "
            "from a node whose VI reference is not supported yet.",
            node,
        )
    raise CodeGenError(
        f"'{name}' has no VI reference: its VI reference input is not wired.",
        node,
    )


def _arguments(node: VINode, ctx: CodeGenContext) -> ast.Dict:
    """The wired inputs of the called VI: each value under the connector-pane
    index of the terminal it is wired to."""
    wired = [
        (t.index, value)
        for t in _slots(node, ctx, "input")
        if (value := ctx.resolve(t.id)) is not None
    ]
    return ast.Dict(
        keys=[ast.Constant(value=index) for index, _ in wired],
        values=[parse_expr(value) for _, value in wired],
    )


def _reference_out(node: VINode, ctx: CodeGenContext, reference: str) -> dict[str, str]:
    """The VI reference out terminal passes the reference on unchanged."""
    term = _frame_terminal(node, ctx, _REFERENCE_OUT)
    return {term.id: reference} if term is not None else {}


def _result_bindings(
    node: VINode, ctx: CodeGenContext, result_var: str
) -> dict[str, str]:
    """Each output of the called VI is an item of what the call returned, under
    the connector-pane index of its terminal."""
    return {t.id: f"{result_var}[{t.index}]" for t in _slots(node, ctx, "output")}


def generate_call(node: VINode, ctx: CodeGenContext) -> CodeFragment:
    """Call By Reference, Start Asynchronous Call or Wait On Asynchronous Call."""
    role = ReferenceCall.of(node)
    reference = parse_expr(_reference(node, ctx))
    bindings = _reference_out(node, ctx, ast.unparse(reference))
    imports = {_VI_SERVER_IMPORT}
    if role is ReferenceCall.WAIT:
        arguments = [reference]
        runtime_call = "wait_on_async_call"
    else:
        registry = parse_expr(ctx.registry_module())
        arguments = [registry, reference, _arguments(node, ctx)]
        runtime_call = (
            "start_async_call" if role is ReferenceCall.START else "call_by_reference"
        )
    call = ast.Call(
        func=parse_expr(f"_vi_server.{runtime_call}"), args=arguments, keywords=[]
    )

    if role is ReferenceCall.START or not _slots(node, ctx, "output"):
        return CodeFragment(
            statements=[ast.Expr(value=call)], bindings=bindings, imports=imports
        )
    result_var = ctx.make_output_var(
        f"{to_function_name(node.name or role.value)}_result", node.id
    )
    bindings.update(_result_bindings(node, ctx, result_var))
    return CodeFragment(
        statements=[build_assign(result_var, call)],
        bindings=bindings,
        imports=imports,
    )


def generate_open(node: PrimitiveNode, ctx: CodeGenContext) -> CodeFragment:
    """Open VI Reference: the function of the VI at the wired path or name. The
    VIs it can open are the generated ones of this process, so the application
    reference, password and type specifier inputs are not read; a path or name of
    a VI that was not generated is an error when the reference opens."""
    by_index = {t.index: t for t in node.terminals if t.direction == "input"}

    def wired(index: int) -> str | None:
        term = by_index.get(index)
        return ctx.resolve(term.id) if term is not None else None

    vi_path = wired(_VI_PATH)
    if vi_path is None:
        path_term = by_index.get(_VI_PATH)
        if path_term is not None and ctx.is_wired(path_term.id):
            raise CodeGenError(
                "Open VI Reference has no value on its VI path input: it is "
                "wired from a node whose value is not supported yet.",
                node,
            )
        raise CodeGenError(
            "Open VI Reference has no VI path: its VI path input is not wired.",
            node,
        )
    registry = ctx.registry_module()
    arguments = [parse_expr(registry), parse_expr(vi_path)]
    options = wired(_OPTIONS)
    if options is not None:
        arguments.append(parse_expr(options))
    out = next((t for t in node.terminals if t.index == _VI_REFERENCE), None)
    call = ast.Call(
        func=parse_expr("_vi_server.open_vi_reference"),
        args=arguments,
        keywords=[],
    )
    if out is None:
        return CodeFragment(
            statements=[ast.Expr(value=call)], imports={_VI_SERVER_IMPORT}
        )
    var_name = ctx.make_output_var("vi_reference", node.id, out.id)
    return CodeFragment(
        statements=[build_assign(var_name, call)],
        bindings={out.id: var_name},
        imports={_VI_SERVER_IMPORT},
    )


def generate_close(node: PrimitiveNode, ctx: CodeGenContext) -> CodeFragment:
    """Close Reference: a VI reference is a function, which needs no closing."""
    return CodeFragment.empty()
