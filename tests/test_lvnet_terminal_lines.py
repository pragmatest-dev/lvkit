"""A node's Terminal lines (spec §3): `in|out <terminal> : <type>` in index order
across both directions, `@k` where the name does not say the index, and the same
token in every reference to the terminal."""

from __future__ import annotations

import dataclasses

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import render_lvnet
from lvkit.graph.netlist_models import (
    ControlRef,
    DefaultValue,
    NetlistInstance,
    NetlistInstanceKind,
    NetlistModule,
    NetlistOutput,
    NetlistTerminalBinding,
    NodeTerminal,
    UnknownDefault,
)
from lvkit.models import LVType, LVTypeKind
from tests.lvnet_lossless import assert_lossless

_TYPES = {
    "I32": LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32"),
    "Boolean": LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Boolean"),
    "String": LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String"),
    "Void": LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Void"),
}

_UID = "10"
_READER_UID = "20"


def _out(
    index: int,
    name: str | None,
    type_text: str = "I32",
    *,
    path: tuple[str, ...] = (),
    read: bool = False,
    uid: str = _UID,
) -> NetlistOutput:
    return NetlistOutput(
        net=NodeTerminal(
            node_uid=uid, name=name, index=index, path=path
        ),
        type=type_text,
        lv_type=_TYPES[type_text],
        read=read,
    )


def _in(
    index: int,
    name: str | None,
    type_text: str = "I32",
    *,
    net: ControlRef | NodeTerminal | None = None,
    path: tuple[str, ...] = (),
) -> NetlistTerminalBinding:
    return NetlistTerminalBinding(
        name=name,
        type=type_text,
        net=net,
        default=None if net is not None else _unwired(type_text),
        lv_type=_TYPES[type_text],
        index=index,
        path=path,
    )


def _unwired(type_text: str) -> DefaultValue:
    return DefaultValue(
        value=UnknownDefault.UNKNOWN,
        type_descriptor=type_text,
        lv_type=_TYPES[type_text],
    )


def _node(
    inputs: list[NetlistTerminalBinding],
    outputs: list[NetlistOutput],
    *,
    uid: str = _UID,
    name: str = "Thing",
    kind: NetlistInstanceKind = NetlistInstanceKind.FUNCTION,
    pattern: int | None = None,
) -> NetlistInstance:
    return NetlistInstance(
        uid=uid,
        name=name,
        occurrence=None,
        inputs=inputs,
        outputs=outputs,
        kind=kind,
        pattern=pattern,
    )


def _module(*body: NetlistInstance) -> NetlistModule:
    return NetlistModule(vi_name="T.vi", inputs=[], outputs=[], body=list(body))


def _lines(module: NetlistModule, *, verbose: bool) -> list[str]:
    text = render_lvnet(module, display_name="T.vi", verbose=verbose)
    return [ln for ln in text.splitlines() if ln.startswith("      ")]


def _round_trip(module: NetlistModule) -> None:
    for verbose in (True, False):
        text = render_lvnet(module, display_name="T.vi", verbose=verbose)
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name="T.vi", verbose=verbose) == text
    text = render_lvnet(module, display_name="T.vi", verbose=True)
    assert_lossless(module, reconstruct_module(parse_lvnet(text)), "T.vi")


def test_terminals_are_in_index_order_across_both_directions() -> None:
    """A subVI call's lines in the spec's order: outputs and inputs interleaved by
    index, `@k` after each gap, an unwired `Void` slot with no line (the call records
    its pattern, which gives the slot)."""
    source = _node(
        inputs=[],
        outputs=[
            _out(0, "a", uid="5", read=True),
            _out(1, "b", uid="5", read=True),
        ],
        uid="5",
        name="Source",
    )
    node = _node(
        inputs=[
            _in(1, None, "Void"),
            _in(4, None, "Void"),
            _in(5, None, "Void"),
            _in(6, None, "Void"),
            _in(7, None, "Void"),
            _in(8, "error in (no error)", net=NodeTerminal("5", "a", 0)),
            _in(9, None, "Void"),
            _in(10, None, "Void"),
            _in(11, "application reference", net=NodeTerminal("5", "b", 1)),
        ],
        outputs=[
            _out(0, "error out"),
            _out(2, "Opened UI?", "Boolean"),
            _out(3, "VI Tester Ref"),
        ],
        kind=NetlistInstanceKind.SUBVI,
        pattern=4815,
    )
    terse = [
        "      out 'error out' : I32",
        "      out 'Opened UI?' : Boolean",
        "      out 'VI Tester Ref' : I32",
        "      in 'error in (no error)' : I32 = 'Source'#5::'a'",
        "      in 'application reference' : I32 = 'Source'#5::'b'",
    ]
    verbose = [
        "      out 'error out'@0 : I32",
        "      out 'Opened UI?'@2 : Boolean",
        "      out 'VI Tester Ref'@3 : I32",
        "      in 'error in (no error)'@8 : I32 = 'Source'#5::'a'",
        "      in 'application reference'@11 : I32 = 'Source'#5::'b'",
    ]
    module = _module(source, node)
    assert _lines(module, verbose=True)[2:] == verbose
    assert _lines(module, verbose=False)[2:] == terse
    _round_trip(module)


def test_a_call_with_no_pattern_or_a_hidden_void_slot_keeps_its_void_lines() -> None:
    """A subVI call whose VI records no connector-pane pattern has nothing to give its
    unwired `Void` slots, so verbose text writes them; a hidden one says so."""
    hidden = dataclasses.replace(_in(4, None, "Void"), hidden=True, default=None)
    inputs = [_in(1, None, "Void"), _in(2, "x"), hidden]
    outputs = [_out(0, "r")]
    kind = NetlistInstanceKind.SUBVI
    without = _node(inputs, outputs, kind=kind)
    assert _lines(_module(without), verbose=True) == [
        "      out 'r'@0 : I32",
        "      in @1 : Void unwired",
        "      in 'x'@2 : I32 unwired ; default ?",
        "      in @4 : Void with (hidden=True)",
    ]
    _round_trip(_module(without))
    given = _node(inputs, outputs, kind=kind, pattern=4812)
    assert _lines(_module(given), verbose=True) == [
        "      out 'r'@0 : I32",
        "      in 'x'@2 : I32 unwired ; default ?",
        "      in @4 : Void with (hidden=True)",
    ]
    assert _lines(_module(given), verbose=False) == [
        "      out 'r' : I32",
        "      in 'x' : I32 unwired ; default ?",
    ]


def test_a_node_that_is_not_a_vi_call_writes_its_unwired_void_terminals() -> None:
    """Verbose text writes the unwired `Void` terminals of any node but a subVI call
    that records its pattern; terse text writes none."""
    node = _node(
        inputs=[_in(1, None, "Void"), _in(2, "x"), _in(4, None, "Void")],
        outputs=[_out(0, "r"), _out(3, None, "Void")],
    )
    module = _module(node)
    assert _lines(module, verbose=True) == [
        "      out 'r'@0 : I32",
        "      in @1 : Void unwired",
        "      in 'x'@2 : I32 unwired ; default ?",
        "      out @3 : Void",
        "      in @4 : Void unwired",
    ]
    assert _lines(module, verbose=False) == [
        "      out 'r' : I32",
        "      in 'x' : I32 unwired ; default ?",
    ]
    _round_trip(module)


def test_a_terminal_name_that_repeats_in_its_direction_carries_its_index() -> None:
    first = _node(inputs=[_in(0, "x"), _in(1, "x")], outputs=[_out(2, "y", read=True)])
    reader = _node(
        inputs=[_in(0, "a", net=NodeTerminal(_UID, "y", 2))],
        outputs=[_out(1, "z", uid=_READER_UID)],
        uid=_READER_UID,
        name="Reader",
    )
    module = _module(first, reader)
    lines = _lines(module, verbose=True)
    assert lines[:3] == [
        "      in 'x'@0 : I32 unwired ; default ?",
        "      in 'x'@1 : I32 unwired ; default ?",
        "      out 'y'@2 : I32",
    ]
    assert lines[3:] == [
        "      in 'a'@0 : I32 = 'Thing'#10::'y'",
        "      out 'z'@1 : I32",
    ]
    _round_trip(module)


def test_the_second_of_two_equal_outputs_is_named_by_its_index() -> None:
    producer = _node(inputs=[], outputs=[_out(0, "v"), _out(1, "v", read=True)])
    reader = _node(
        inputs=[_in(0, "a", net=NodeTerminal(_UID, "v", 1))],
        outputs=[],
        uid=_READER_UID,
        name="Reader",
    )
    text = render_lvnet(_module(producer, reader), display_name="T.vi", verbose=True)
    assert "      in 'a'@0 : I32 = 'Thing'#10::'v'@1\n" in text + "\n"
    _round_trip(_module(producer, reader))


def test_an_unnamed_terminal_is_its_index_and_a_name_of_digits_is_a_name() -> None:
    node = _node(inputs=[_in(0, "3"), _in(1, None), _in(3, None)], outputs=[])
    assert _lines(_module(node), verbose=True) == [
        "      in '3'@0 : I32 unwired ; default ?",
        "      in @1 : I32 unwired ; default ?",
        "      in @3 : I32 unwired ; default ?",
    ]
    _round_trip(_module(node))


def test_a_reference_to_an_unnamed_terminal_is_its_index() -> None:
    producer = _node(inputs=[], outputs=[_out(0, None, read=True)])
    reader = _node(
        inputs=[_in(0, "a", net=NodeTerminal(_UID, None, 0))],
        outputs=[],
        uid=_READER_UID,
        name="Reader",
    )
    module = _module(producer, reader)
    text = render_lvnet(module, display_name="T.vi", verbose=True)
    assert "      in 'a'@0 : I32 = 'Thing'#10::@0\n" in text + "\n"
    _round_trip(module)


def test_a_name_holding_the_lines_own_separators_is_read_back() -> None:
    producer = _node(inputs=[], outputs=[_out(0, "x = 0?", "Boolean", read=True)])
    reader = _node(
        inputs=[_in(0, "y", "Boolean", net=NodeTerminal(_UID, "x = 0?", 0))],
        outputs=[_out(1, "a : b", uid=_READER_UID)],
        uid=_READER_UID,
        name="Reader",
    )
    module = _module(producer, reader)
    lines = _lines(module, verbose=True)
    assert "      out 'x = 0?'@0 : Boolean" in lines
    assert "      in 'y'@0 : Boolean = 'Thing'#10::'x = 0?'" in lines
    assert "      out 'a : b'@1 : I32" in lines
    _round_trip(module)


def test_a_quote_and_a_backslash_in_a_name_are_escaped() -> None:
    node = _node(inputs=[], outputs=[_out(0, "it's"), _out(1, "a\\b")])
    assert _lines(_module(node), verbose=True) == [
        "      out 'it\\'s'@0 : I32",
        "      out 'a\\\\b'@1 : I32",
    ]
    _round_trip(_module(node))


def test_an_element_names_its_path() -> None:
    producer = _node(
        inputs=[],
        outputs=[
            _out(0, "Action"),
            _out(
                1,
                "Mode",
                path=("Support", "Mode"),
                read=True,
            ),
        ],
        name="Unbundle By Name",
    )
    reader = _node(
        inputs=[
            _in(
                0,
                "Action",
                net=NodeTerminal(
                    _UID, "Mode", 1, path=("Support", "Mode")
                ),
            )
        ],
        outputs=[],
        uid=_READER_UID,
        name="Reader",
    )
    module = _module(producer, reader)
    lines = _lines(module, verbose=True)
    assert lines[:2] == [
        "      out 'Action'@0 : I32",
        "      out 'Support'.'Mode'@1 : I32",
    ]
    assert lines[2] == (
        "      in 'Action'@0 : I32 = 'Unbundle By Name'#10::'Support'.'Mode'"
    )
    _round_trip(module)


def test_a_property_row_always_carries_its_index() -> None:
    node = _node(
        inputs=[],
        outputs=[_out(0, "Label.Text", "String"), _out(1, "Visible", "Boolean")],
        name="Property Node",
        kind=NetlistInstanceKind.PROPERTY_NODE,
    )
    assert _lines(_module(node), verbose=True) == [
        "      out 'Label.Text'@0 : String",
        "      out 'Visible'@1 : Boolean",
    ]
    _round_trip(_module(node))
