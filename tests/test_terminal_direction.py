"""One terminal-direction value set for graph terminals and catalog terminals,
and describe's ``## Dependencies`` ports of a catalog-only dependency read from
it in the catalog's connector-pane order."""

from __future__ import annotations

import pytest

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.models import VINode
from lvkit.graph.op_walk import ComponentPort, _subvi_ports
from lvkit.models import LVType, LVTypeKind, Terminal, TerminalDirection
from lvkit.primitive_resolver.models import PrimitiveTerminal
from lvkit.vilib_resolver import VITerminal, get_resolver


def test_the_direction_is_its_raw_value() -> None:
    assert TerminalDirection.INPUT == "input"
    assert f"{TerminalDirection.OUTPUT}" == "output"
    assert TerminalDirection.of(True) is TerminalDirection.OUTPUT
    assert TerminalDirection.of(False) is TerminalDirection.INPUT


def test_catalog_terminals_read_the_same_values() -> None:
    assert VITerminal(name="x", direction="input").direction is TerminalDirection.INPUT
    assert (
        PrimitiveTerminal(index=0, direction="output").direction
        is TerminalDirection.OUTPUT
    )


def test_a_catalog_only_dependency_shows_its_ports_in_pane_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``DAQmx Start Task.vi`` is not loaded; describe reads its catalog entry.
    The call records no terminals here, so no port has a type."""
    recorded = "<vilib>/DAQmx/configure/task.llb/DAQmx Start Task.vi"
    entry = get_resolver().resolve_recorded(recorded)
    assert entry is not None
    graph = InMemoryVIGraph()
    monkeypatch.setattr(graph, "loaded_callee_key", lambda node: None)
    call = VINode(id="c", vi_path="caller.vi", qualified_path=recorded)
    ports = _subvi_ports(graph, call)
    assert ports is not None
    ins, outs = ports
    assert [p.name for p in ins] == [
        t.name
        for t in sorted(entry.terminals, key=lambda t: t.index or 0)
        if t.direction is TerminalDirection.INPUT
    ]
    assert [(p.name, p.lv_type, p.recorded) for p in ins] == [
        ("task in", None, False)
    ]
    assert [(p.name, p.lv_type, p.recorded) for p in outs] == [
        ("task out", None, False)
    ]


def test_a_catalog_terminal_at_a_position_the_call_marks_unused_is_no_port(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DCAF's From CSV File.vi calls a copy of an older File Dialog block: the
    call records ``Void`` at the positions where the catalog's newer block has
    ``selection mode`` (5) and ``selected paths`` (6), so neither is a port.
    Other positions keep the catalog's name and the type the call records."""
    recorded = "<vilib>/express/express input/FileDialogBlock.llb/subFile Dialog.vi"
    graph = InMemoryVIGraph()
    monkeypatch.setattr(graph, "loaded_callee_key", lambda node: None)
    void = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Void")
    path = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Path")
    call = VINode(
        id="c",
        vi_path="caller.vi",
        qualified_path=recorded,
        terminals=[
            Terminal(id="t0", index=0, direction=TerminalDirection.INPUT, lv_type=path),
            Terminal(
                id="t4", index=4, direction=TerminalDirection.OUTPUT, lv_type=path
            ),
            Terminal(id="t5", index=5, direction=TerminalDirection.INPUT, lv_type=void),
            Terminal(id="t6", index=6, direction=TerminalDirection.INPUT, lv_type=void),
        ],
    )
    ports = _subvi_ports(graph, call)
    assert ports is not None
    ins, outs = ports
    names = [p.name for p in ins + outs]
    assert "selection mode" not in names
    assert "selected paths" not in names
    assert ins[0] == ComponentPort(name="start path", lv_type=path)
    assert ComponentPort(name="selected path", lv_type=path) in outs
    # A position the call records nothing for keeps the catalog's terminal.
    assert ComponentPort(name="prompt", lv_type=None, recorded=False) in ins
