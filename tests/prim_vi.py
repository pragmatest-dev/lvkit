"""Build, generate and run a one-primitive VI for codegen tests.

``generate_one`` makes a VI with a control for every wired input terminal and an
indicator for every wired output terminal of a single primitive node, runs it
through ``build_module`` and executes the Python, so a test asserts what the
generated function returns.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from lvkit.codegen.builder import build_module
from lvkit.graph.models import PrimitiveNode, VIContext, Wire
from lvkit.models import FPTerminal, LVType, LVTypeKind, Terminal
from tests.helpers import build_graph


def scalar(underlying: str) -> LVType:
    return LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=underlying)


def array_of(element: LVType, dimensions: int = 1) -> LVType:
    return LVType(kind=LVTypeKind.ARRAY, element_type=element, dimensions=dimensions)


@dataclass
class Pin:
    """One terminal of the primitive: its index, direction, type and whether a
    wire reaches it (a control for an input, an indicator for an output)."""

    index: int
    direction: str
    lv_type: LVType | None = None
    wired: bool = True


@dataclass
class Generated:
    source: str
    run: Callable[..., Any]
    node: PrimitiveNode


def generate_one(prim_id: int, name: str, pins: list[Pin]) -> Generated:
    vi_name = "Prim Test.vi"
    inputs: list[FPTerminal] = []
    outputs: list[FPTerminal] = []
    terminals: list[Terminal] = []
    wires: list[Wire] = []
    for pin in pins:
        tid = f"p:{pin.direction}{pin.index}"
        terminals.append(
            Terminal(
                id=tid, index=pin.index, direction=pin.direction, lv_type=pin.lv_type
            )
        )
        if not pin.wired:
            continue
        fp = FPTerminal(
            id=f"fp:{pin.direction}{pin.index}",
            index=len(inputs) if pin.direction == "input" else len(outputs),
            direction="input" if pin.direction == "input" else "output",
            name=f"{pin.direction}_{pin.index}",
            is_public=True,
            is_indicator=pin.direction == "output",
            lv_type=pin.lv_type,
        )
        if pin.direction == "input":
            inputs.append(fp)
            wires.append(
                Wire.from_terminals(from_terminal_id=fp.id, to_terminal_id=tid)
            )
        else:
            outputs.append(fp)
            wires.append(
                Wire.from_terminals(from_terminal_id=tid, to_terminal_id=fp.id)
            )
    node = PrimitiveNode(
        id="prim", vi_path=vi_name, name=name, prim_id=prim_id, terminals=terminals
    )
    context = VIContext(name=vi_name, inputs=inputs, outputs=outputs, data_flow=wires)
    graph = build_graph(context, vi_name, [node])
    source = build_module(context, vi_name, graph=graph)
    namespace: dict[str, Any] = {}
    exec(compile(source, vi_name, "exec"), namespace)  # noqa: S102
    function = namespace["prim_test"]

    def run(*args: Any) -> Any:
        """The function's result: the value of a lone output, else the tuple."""
        result = function(*args)
        return result[0] if len(outputs) == 1 else result

    return Generated(source, run, node)
