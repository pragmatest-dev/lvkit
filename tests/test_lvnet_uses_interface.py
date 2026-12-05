"""A ``uses:`` entry's connector-pane lines (spec §3, §5, §7a): ``in|out '<name>'@k:
<type> [<requirement>] [; default <value>]``, verbose only, no source and no
settings; every line reads back to its name, direction, type, pane slot,
requirement and default."""

from __future__ import annotations

import dataclasses

import pytest

from lvkit.graph.interface_order import WiringRequirement
from lvkit.graph.lvnet_parse import LvnetParseError, parse_lvnet
from lvkit.graph.lvnet_reconstruct import _reconstruct_dependency
from lvkit.graph.lvnet_type_read import TypeTable
from lvkit.graph.lvnet_uses_block import render_lvnet_uses
from lvkit.graph.netlist_models import (
    ConnectorPaneTerminal,
    DependencyKind,
    NetlistDependency,
)
from lvkit.models import LVType, LVTypeKind

_ENTRY = "    subvi 'Sub.vi' with (path=\"./Sub.vi\")"
_UNDERLYING = {"I32": "NumInt32", "Boolean": "Boolean"}


def _pane(
    name: str,
    direction: str,
    index: int | None,
    requirement: WiringRequirement,
    type_name: str = "I32",
) -> ConnectorPaneTerminal:
    return ConnectorPaneTerminal(
        name=name,
        type=type_name,
        direction=direction,
        index=index,
        wiring_requirement=requirement,
        default=None,
        lv_type=LVType(
            kind=LVTypeKind.PRIMITIVE, underlying_type=_UNDERLYING[type_name]
        ),
    )


def _dependency(*terminals: ConnectorPaneTerminal) -> NetlistDependency:
    return NetlistDependency(
        kind=DependencyKind.SUBVI,
        qualified="Sub.vi",
        path="./Sub.vi",
        interface=list(terminals),
    )


def _lines(dep: NetlistDependency, *, verbose: bool) -> list[str]:
    lines: list[str] = []
    render_lvnet_uses([dep], lines, verbose=verbose)
    return lines[1:]


def _read(lines: list[str]) -> NetlistDependency:
    body = "\n".join(lines)
    parsed = parse_lvnet(
        f"vi 'X':\n  uses:\n{body}\n  front-panel:\n    pattern 4815\n"
        "  block-diagram:\n"
    )
    (entry,) = parsed.uses
    return _reconstruct_dependency(entry, TypeTable())


def test_each_terminal_is_one_line_with_its_slot_and_requirement() -> None:
    dep = _dependency(
        _pane("x", "input", 11, WiringRequirement.REQUIRED),
        _pane("it's", "input", 10, WiringRequirement.OPTIONAL),
        _pane("x", "input", 9, WiringRequirement.RECOMMENDED),
        _pane("error in (no error)", "input", 8, WiringRequirement.UNKNOWN),
        _pane("Opened UI?", "output", 2, WiringRequirement.RECOMMENDED, "Boolean"),
    )
    lines = _lines(dep, verbose=True)
    assert lines[1:] == [
        "      in 'x'@11 : I32 required ; default ?",
        "      in 'it\\'s'@10 : I32 optional ; default ?",
        "      in 'x'@9 : I32 ; default ?",
        "      in 'error in (no error)'@8 : I32 ? ; default ?",
        "      out 'Opened UI?'@2 : Boolean ; default ?",
    ]
    assert _lines(dep, verbose=False) == [lines[0]]


def test_a_line_reads_back_to_its_name_direction_slot_and_requirement() -> None:
    dep = _dependency(
        _pane("x", "input", 11, WiringRequirement.REQUIRED),
        _pane("it's", "input", 10, WiringRequirement.OPTIONAL),
        _pane("error in", "input", 8, WiringRequirement.UNKNOWN),
        _pane("out", "output", 0, WiringRequirement.RECOMMENDED),
    )
    rebuilt = _read(_lines(dep, verbose=True))
    assert [
        (t.name, t.direction, t.index, t.wiring_requirement, t.type)
        for t in rebuilt.interface
    ] == [
        (t.name, t.direction, t.index, t.wiring_requirement, t.type)
        for t in dep.interface
    ]


def test_a_terminal_off_the_pane_has_no_slot_and_no_requirement() -> None:
    dep = _dependency(_pane("x", "input", None, WiringRequirement.UNKNOWN))
    lines = _lines(dep, verbose=True)
    assert lines[1:] == ["      in 'x' : I32 ; default ?"]
    assert _read(lines).interface[0].index is None


def test_a_source_on_an_interface_line_is_refused() -> None:
    with pytest.raises(LvnetParseError):
        _read([_ENTRY, "      in 'x'@0 : I32 = y"])


def test_an_interface_line_has_no_settings() -> None:
    with pytest.raises(LvnetParseError, match="no uid and no settings"):
        _read([_ENTRY, "      in 'x'@0 : I32 with (visible=False)"])


def test_a_default_is_written_when_it_is_not_the_types_own_and_reads_back() -> None:
    held = _pane("x", "input", 0, WiringRequirement.RECOMMENDED)
    held = dataclasses.replace(held, default=7)
    empty = dataclasses.replace(
        _pane("y", "input", 1, WiringRequirement.RECOMMENDED), default=0
    )
    unknown = _pane("z", "input", 2, WiringRequirement.RECOMMENDED)
    dep = _dependency(held, empty, unknown)
    lines = _lines(dep, verbose=True)
    assert lines[1:] == [
        "      in 'x'@0 : I32 ; default 7",
        "      in 'y'@1 : I32",
        "      in 'z'@2 : I32 ; default ?",
    ]
    rebuilt = _read(lines)
    assert [t.default for t in rebuilt.interface] == [7, 0, None]
