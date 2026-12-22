"""The function generated for a VI starts an unwired cluster or array input at the
value its control was saved with, also when the control was saved without its
typedef and takes the typedef's field names from the other end of its wire."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from lvkit.codegen.builder import build_module
from lvkit.graph.models import VIContext, Wire
from lvkit.graph.typedef_copy import value_named_as
from lvkit.models import ClusterField, FPTerminal, LVType, LVTypeKind, TerminalDirection
from tests.helpers import build_graph, exec_generated

_I32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
_STR = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String")


def _cluster(*fields: tuple[str, LVType], typedef: str | None = None) -> LVType:
    return LVType(
        kind=LVTypeKind.CLUSTER,
        typedef_name=typedef,
        fields=[ClusterField(name=name, type=kind) for name, kind in fields],
    )


def _array(element: LVType) -> LVType:
    return LVType(kind=LVTypeKind.ARRAY, underlying_type="Array", element_type=element)


def _pane(
    name: str, direction: TerminalDirection, lv_type: LVType, saved: object
) -> FPTerminal:
    return FPTerminal(
        id=f"fp:{name}",
        index=0 if direction == TerminalDirection.INPUT else 1,
        direction=direction,
        wiring_rule=2,
        name=name,
        is_public=True,
        is_indicator=direction == TerminalDirection.OUTPUT,
        lv_type=lv_type,
        default_value=None if saved is None else repr(saved),
        default_structured=saved,
    )


def _run(control: LVType, indicator: LVType, saved: object, **wired: Any) -> Any:
    """The output of a VI that wires its one control to its one indicator."""
    context = VIContext(
        name="Pass.vi",
        inputs=[_pane("settings", TerminalDirection.INPUT, control, saved)],
        outputs=[_pane("value", TerminalDirection.OUTPUT, indicator, None)],
        data_flow=[
            Wire.from_terminals(
                from_terminal_id="fp:settings", to_terminal_id="fp:value"
            )
        ],
    )
    graph = build_graph(context, context.name, [])
    graph._propagate_types_and_rematch(graph._graph, {context.name})
    # The interface the generator reads is the graph's own control terminal.
    vi_node = graph.get_graph_node(context.name)
    assert vi_node is not None
    pane = next(t for t in vi_node.terminals if t.id == "fp:settings")
    context.inputs = [pane.model_copy(update={"direction": "input"})]
    source = build_module(context, context.name, graph=graph)
    namespace: dict = {}
    exec_generated(source, namespace, context.name)
    return namespace["pass_"](**wired).value


def test_an_unwired_cluster_starts_at_its_saved_value() -> None:
    cluster = _cluster(("Maximum Time", _I32), ("Name", _STR))
    saved = {"Maximum Time": "10000", "Name": "'CH1'"}
    assert _run(cluster, cluster, saved) == (10000, "CH1")
    assert _run(cluster, cluster, saved, settings=(5, "CH2")) == (5, "CH2")


def test_an_unwired_array_starts_at_its_saved_value() -> None:
    array = _array(_I32)
    assert _run(array, array, ["32", "32"]) == [32, 32]


def test_a_control_saved_without_its_typedef_keeps_its_value() -> None:
    saved_type = _cluster(
        ("Spec", _cluster(("DNL_Font", _STR), ("Size", _I32))), ("On", _I32)
    )
    typedef = _cluster(
        ("Spec", _cluster(("Font", _STR), ("Size", _I32))),
        ("On", _I32),
        typedef="Text.ctl",
    )
    value = {"Spec": {"DNL_Font": "'Small Fonts'", "Size": "8"}, "On": "1"}
    started = _run(saved_type, typedef, value)
    assert isinstance(started, SimpleNamespace)
    assert vars(started) == {"spec": ("Small Fonts", 8), "on": 1}


def test_a_value_takes_the_names_at_its_fields_positions() -> None:
    was = _cluster(("a", _I32), ("a", _array(_cluster(("b", _I32)))))
    now = _cluster(("x", _I32), ("y", _array(_cluster(("z", _I32)))))
    value = {"a": "1", "a (2)": [{"b": "2"}, {"b": "3"}]}
    assert value_named_as(value, was, now) == {
        "x": "1",
        "y": [{"z": "2"}, {"z": "3"}],
    }
    grid = [[{"b": "1"}], [{"b": "2"}]]
    two_d = _array(_cluster(("b", _I32))), _array(_cluster(("z", _I32)))
    assert value_named_as(grid, *two_d) == [[{"z": "1"}], [{"z": "2"}]]


def test_a_value_whose_types_do_not_correspond_is_unchanged() -> None:
    value = {"a": "1"}
    longer = _cluster(("x", _I32), ("y", _I32))
    assert value_named_as(value, _cluster(("a", _I32)), longer) is value
    assert value_named_as(value, None, longer) is value
    assert value_named_as("7", _I32, _STR) == "7"
