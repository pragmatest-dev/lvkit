"""A `subvi` or `function` node is `'<name>'#<uid>` where it is declared and wherever
a wire reads it (spec §9); a node with Terminal lines ends its line in `:`, and a
`subvi` writes its identity after the handle only when it differs from the name
(spec §7). Every other kind keeps its `<base>_<uid>` handle."""

from __future__ import annotations

import pytest

from lvkit.graph.lvnet_handles import (
    read_name_handle,
    require_name_handle,
    split_reference,
)
from lvkit.graph.lvnet_parse import LvnetParseError, parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import render_lvnet
from lvkit.graph.netlist_models import (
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

_I32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")


def _out(uid: str, name: str, index: int = 0, *, read: bool = False) -> NetlistOutput:
    return NetlistOutput(
        net=NodeTerminal(node_uid=uid, name=name, index=index),
        type="I32",
        lv_type=_I32,
        read=read,
    )


def _in(name: str, index: int, source: NodeTerminal | None) -> NetlistTerminalBinding:
    return NetlistTerminalBinding(
        name=name,
        type="I32",
        net=source,
        default=None
        if source is not None
        else DefaultValue(UnknownDefault.UNKNOWN, "I32", _I32),
        lv_type=_I32,
        index=index,
    )


def _node(
    uid: str,
    name: str,
    kind: NetlistInstanceKind,
    *,
    inputs: list[NetlistTerminalBinding] | None = None,
    outputs: list[NetlistOutput] | None = None,
    qualified_name: str | None = None,
    object_name: str | None = None,
) -> NetlistInstance:
    return NetlistInstance(
        uid=uid,
        name=name,
        occurrence=None,
        inputs=inputs or [],
        outputs=outputs or [],
        kind=kind,
        qualified_name=qualified_name or name,
        object_name=object_name,
    )


def _module(*body: NetlistInstance) -> NetlistModule:
    return NetlistModule(vi_name="T.vi", inputs=[], outputs=[], body=list(body))


def _text(module: NetlistModule, *, verbose: bool = True) -> str:
    return render_lvnet(module, display_name="T.vi", verbose=verbose)


def _body(module: NetlistModule, *, verbose: bool = True) -> list[str]:
    return _text(module, verbose=verbose).splitlines()[2:]


def _round_trip(module: NetlistModule) -> None:
    for verbose in (True, False):
        text = _text(module, verbose=verbose)
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert _text(rebuilt, verbose=verbose) == text
    rebuilt = reconstruct_module(parse_lvnet(_text(module)))
    assert_lossless(module, rebuilt, "T.vi")
    for before, after in zip(module.body, rebuilt.body, strict=True):
        assert isinstance(before, NetlistInstance)
        assert isinstance(after, NetlistInstance)
        if before.kind in (NetlistInstanceKind.FUNCTION, NetlistInstanceKind.SUBVI):
            assert (after.uid, after.name) == (before.uid, before.name)
            assert after.qualified_name == before.qualified_name


def _chain(
    producer_name: str, kind: NetlistInstanceKind, consumer_kind=None, **extra
) -> NetlistModule:
    producer = _node(
        "10",
        producer_name,
        kind,
        outputs=[_out("10", "v", read=True)],
        **extra,
    )
    consumer = _node(
        "20",
        "Reader",
        consumer_kind or NetlistInstanceKind.FUNCTION,
        inputs=[_in("a", 0, NodeTerminal("10", "v", 0))],
    )
    return _module(producer, consumer)


def test_a_function_is_its_name_and_uid_and_a_wire_names_the_same_handle() -> None:
    module = _chain("Array Size", NetlistInstanceKind.FUNCTION)
    assert _body(module, verbose=True) == [
        "    function 'Array Size'#10:",
        "      out 'v'@0 : I32",
        "    function 'Reader'#20:",
        "      in 'a'@0 : I32 = 'Array Size'#10::'v'",
    ]
    assert _body(module, verbose=False) == [
        "    function 'Array Size'#10:",
        "      out 'v' : I32",
        "    function 'Reader'#20:",
        "      in 'a' : I32 = 'Array Size'#10::'v'",
    ]
    _round_trip(module)


def test_a_subvi_writes_its_identity_after_the_handle_only_when_it_differs() -> None:
    module = _chain(
        "run.vi",
        NetlistInstanceKind.SUBVI,
        qualified_name="TestCase.lvclass:run.vi",
    )
    assert _body(module)[0] == "    subvi 'run.vi'#10 : 'TestCase.lvclass:run.vi':"
    plain = _chain("run.vi", NetlistInstanceKind.SUBVI)
    assert _body(plain)[0] == "    subvi 'run.vi'#10:"
    _round_trip(module)
    _round_trip(plain)


def test_two_calls_of_one_name_have_two_handles() -> None:
    first = _node(
        "10", "Add", NetlistInstanceKind.SUBVI, outputs=[_out("10", "s", read=True)]
    )
    second = _node(
        "11", "Add", NetlistInstanceKind.SUBVI, outputs=[_out("11", "s", read=True)]
    )
    reader = _node(
        "20",
        "Reader",
        NetlistInstanceKind.FUNCTION,
        inputs=[
            _in("a", 0, NodeTerminal("10", "s", 0)),
            _in("b", 1, NodeTerminal("11", "s", 0)),
        ],
    )
    module = _module(first, second, reader)
    assert _body(module)[4:] == [
        "    function 'Reader'#20:",
        "      in 'a'@0 : I32 = 'Add'#10::'s'",
        "      in 'b'@1 : I32 = 'Add'#11::'s'",
    ]
    _round_trip(module)


@pytest.mark.parametrize(
    ("name", "handle"),
    [
        ("it's", "'it\\'s'#10"),
        ("a : b", "'a : b'#10"),
        ("x = y", "'x = y'#10"),
        ("a::b", "'a::b'#10"),
        ("back\\slash", "'back\\\\slash'#10"),
        ("Foo with (a=b)", "'Foo with (a=b)'#10"),
        ("a ; b", "'a ; b'#10"),
    ],
)
def test_a_name_holding_the_lines_own_separators_is_one_quoted_name(
    name: str, handle: str
) -> None:
    for kind in (NetlistInstanceKind.FUNCTION, NetlistInstanceKind.SUBVI):
        module = _chain(name, kind)
        body = _body(module)
        keyword = "function" if kind is NetlistInstanceKind.FUNCTION else "subvi"
        assert body[0] == f"    {keyword} {handle}:"
        assert body[3] == f"      in 'a'@0 : I32 = {handle}::'v'"
        _round_trip(module)


def test_a_call_with_no_terminal_line_has_no_closing_colon() -> None:
    module = _module(_node("10", "Nothing", NetlistInstanceKind.SUBVI))
    assert _body(module) == ["    subvi 'Nothing'#10"]
    _round_trip(module)


def test_a_function_reads_back_among_a_property_nodes() -> None:
    module = _chain(
        "Property Node",
        NetlistInstanceKind.PROPERTY_NODE,
        consumer_kind=NetlistInstanceKind.FUNCTION,
        object_name="Bool",
    )
    assert _body(module) == [
        "    property-node#10 with (stored-class='Bool'):",
        "      out 'v'@0 : I32",
        "    function 'Reader'#20:",
        "      in 'a'@0 : I32 = property-node#10::'v'",
    ]
    text = _text(module)
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert _text(rebuilt) == text


def test_a_function_that_is_a_wire_source_for_a_property_node() -> None:
    producer = _node(
        "10",
        "Increment",
        NetlistInstanceKind.FUNCTION,
        outputs=[_out("10", "x+1", read=True)],
    )
    prop = _node(
        "20",
        "Property Node",
        NetlistInstanceKind.PROPERTY_NODE,
        inputs=[_in("Value", 0, NodeTerminal("10", "x+1", 0))],
    )
    module = _module(producer, prop)
    assert _body(module)[2:] == [
        "    property-node#20:",
        "      in 'Value'@0 : I32 = 'Increment'#10::'x+1'",
    ]
    text = _text(module)
    assert _text(reconstruct_module(parse_lvnet(text))) == text


@pytest.mark.parametrize(
    "text",
    [
        "function Add_1 : Add",
        "subvi Add_1 : Add",
        "function 'Add'",
        "function 'Add'#x",
        "function 'Add'#1 : Add",
        "subvi 'Add'#1 : Add.vi",
        "subvi 'Add'#1 : 'a' 'b'",
    ],
)
def test_a_header_that_is_not_a_name_handle_is_refused(text: str) -> None:
    document = f"vi 'T.vi':\n  block-diagram:\n    {text}:\n      in 'x' : I32 = a\n"
    with pytest.raises(LvnetParseError):
        parse_lvnet(document)


def test_the_handle_reader_and_the_reference_splitter() -> None:
    handle = read_name_handle("'a : b'#12::'x'@1")
    assert handle is not None
    assert (handle[0].name, handle[0].uid, handle[1]) == ("a : b", "12", 10)
    assert split_reference("'a::b'#12::'x'@1") == ("'a::b'#12", "'x'@1")
    assert split_reference("Thing_10::'x'") == ("Thing_10", "'x'")
    assert split_reference("'a'#1") is None
    assert split_reference("'a'_10::x") == ("'a'_10", "x")
    assert read_name_handle("Thing_10") is None
    assert require_name_handle("'a'#3", "here").uid == "3"
    with pytest.raises(LvnetParseError):
        require_name_handle("'a'#3x", "here")
