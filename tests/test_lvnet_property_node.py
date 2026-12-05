"""Property and Invoke Nodes (spec §7): the class, method and control are settings of
the header, the hidden reference terminals carry NI's names, a row is named by its
segments and carries one code per segment, and a row whose class type differs from
the node's reference type says so."""

from __future__ import annotations

from dataclasses import replace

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
    NetlistPropertyAccess,
    NetlistTerminalBinding,
    NodeTerminal,
    ReferenceTarget,
    ReferenceTargetKind,
    UnknownDefault,
)
from lvkit.models import LVType, LVTypeKind
from tests.lvnet_lossless import assert_lossless

_U8 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumUInt8")
_BOOL = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Boolean")
_ERROR = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Cluster")
_REFNUM = LVType(
    kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum", ref_type="LVObjCtl"
)


def _in(
    name: str | None,
    index: int,
    lv_type: LVType,
    *,
    path: tuple[str, ...] = (),
    hidden: bool = False,
) -> NetlistTerminalBinding:
    return NetlistTerminalBinding(
        name=name,
        type=lv_type.type_descriptor() or "?",
        net=None,
        default=None
        if hidden
        else DefaultValue(UnknownDefault.UNKNOWN, lv_type.type_descriptor(), lv_type),
        lv_type=lv_type,
        index=index,
        path=path,
        hidden=hidden,
    )


def _out(
    uid: str,
    name: str | None,
    index: int,
    lv_type: LVType,
    *,
    path: tuple[str, ...] = (),
    hidden: bool = False,
    read: bool = False,
) -> NetlistOutput:
    return NetlistOutput(
        net=NodeTerminal(uid, name, index, path),
        type=lv_type.type_descriptor() or "?",
        lv_type=lv_type,
        hidden=hidden,
        read=read,
    )


def _property_node(*, class_type: LVType | None = None) -> NetlistInstance:
    return NetlistInstance(
        uid="16295",
        name="Abort",
        occurrence=None,
        inputs=[
            _in("reference", 0, _REFNUM, hidden=True),
            _in("Text", 4, _U8, path=("Label", "Text")),
        ],
        outputs=[
            _out("16295", "reference out", 1, _REFNUM, hidden=True),
            _out("16295", "SampClk.Rate", 5, _U8),
        ],
        kind=NetlistInstanceKind.PROPERTY_NODE,
        object_name="Bool",
        object_method_id="0045",
        reference=ReferenceTarget(
            ReferenceTargetKind.CONTROL, ControlRef("Abort", None)
        ),
        label="Abort",
        label_visible=True,
        properties=[
            NetlistPropertyAccess(
                "Label.Text",
                "write",
                None,
                index=4,
                segments=("Label", "Text"),
                codes=(11, 12),
            ),
            NetlistPropertyAccess(
                "SampClk.Rate",
                "read",
                NodeTerminal("16295", "SampClk.Rate", 5),
                index=5,
                segments=("SampClk.Rate",),
                codes=(4932,),
                class_type=_REFNUM,
            ),
        ],
    )


def _invoke_node() -> NetlistInstance:
    return NetlistInstance(
        uid="17125",
        name="Invoke Node",
        occurrence=None,
        inputs=[_in("reference", 0, _REFNUM, hidden=True)],
        outputs=[_out("17125", None, 9, _BOOL)],
        kind=NetlistInstanceKind.INVOKE_NODE,
        object_name="Tree (strict)",
        method_name="Point To Row Column",
        method_code=1969895445,
        object_method_id="0046",
    )


def _module(*body: NetlistInstance) -> NetlistModule:
    return NetlistModule(vi_name="T.vi", inputs=[], outputs=[], body=list(body))


def _lines(module: NetlistModule, *, verbose: bool) -> list[str]:
    return render_lvnet(module, display_name="T.vi", verbose=verbose).splitlines()[2:]


def test_a_property_node_is_written_in_verbose_text() -> None:
    assert _lines(_module(_property_node()), verbose=True) == [
        "    property-node#16295 with (object=front-panel::'Abort', stored-class='Bool', "  # noqa: E501
        'label="Abort", label-visible=True, object-method-id="0045"):',
        "      in 'reference'@0 : VIServerRefnum{?} with (hidden=True)",
        "      out 'reference out'@1 : VIServerRefnum{?} with (hidden=True)",
        "      in 'Label'.'Text'@4 : U8 with (property-code=[11, 12]) unwired ; default ?",  # noqa: E501
        "      out 'SampClk.Rate'@5 : U8 "
        "with (property-code=[4932], class-type=VIServerRefnum{?})",
    ]


def test_terse_text_leaves_out_hidden_terminals_and_stored_facts() -> None:
    assert _lines(_module(_property_node()), verbose=False) == [
        "    property-node#16295 with ("
        "object=front-panel::'Abort', label=\"Abort\"):",
        "      in 'Label'.'Text' : U8 with (property-code=[11, 12]) unwired ; default ?",  # noqa: E501
        "      out 'SampClk.Rate' : U8 "
        "with (property-code=[4932], class-type=VIServerRefnum{?})",
    ]


def test_an_invoke_node_names_its_method_in_its_header() -> None:
    lines = _lines(_module(_invoke_node()), verbose=True)
    assert lines[0] == (
        "    invoke-node 'Point To Row Column'#17125 with ("
        "stored-class='Tree (strict)', method-code=1969895445, "
        'object-method-id="0046"):'
    )
    assert _lines(_module(_invoke_node()), verbose=False)[0] == (
        "    invoke-node 'Point To Row Column'#17125:"
    )


def test_an_invoke_node_with_no_stored_method_has_no_name() -> None:
    node = replace(_invoke_node(), method_name=None, method_code=None)
    module = _module(node)
    lines = _lines(module, verbose=True)
    assert lines[0].startswith(
        "    invoke-node#17125 with (stored-class='Tree (strict)'"
    )
    for verbose in (True, False):
        text = render_lvnet(module, display_name="T.vi", verbose=verbose)
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name="T.vi", verbose=verbose) == text
        assert rebuilt.body[0].method_name is None  # type: ignore[union-attr]


def test_property_and_invoke_nodes_read_back_what_was_written() -> None:
    module = _module(_property_node(), _invoke_node())
    for verbose in (True, False):
        text = render_lvnet(module, display_name="T.vi", verbose=verbose)
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name="T.vi", verbose=verbose) == text
    text = render_lvnet(module, display_name="T.vi", verbose=True)
    assert_lossless(module, reconstruct_module(parse_lvnet(text)), "T.vi")
