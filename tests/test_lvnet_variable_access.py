"""A Global Variable's one value terminal is read or written: terse text has no
`@k`, so a node read from it is a write when its first line is an input (spec §3)."""

from __future__ import annotations

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import render_lvnet
from lvkit.graph.netlist_models import (
    NetlistInstance,
    NetlistInstanceKind,
    NetlistModule,
    NetlistOutput,
    NetlistTerminalBinding,
    NodeTerminal,
)
from lvkit.models import LVType, LVTypeKind
from tests.lvnet_lossless import assert_lossless

_BOOLEAN = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Boolean")


def _source(*, read: bool) -> NetlistInstance:
    return NetlistInstance(
        uid="5",
        name="Source",
        occurrence=None,
        inputs=[],
        outputs=[
            NetlistOutput(
                net=NodeTerminal("5", "a", 0),
                type="Boolean",
                lv_type=_BOOLEAN,
                read=read,
            )
        ],
        kind=NetlistInstanceKind.FUNCTION,
    )


def _global(*, write: bool) -> NetlistInstance:
    inputs = []
    outputs = []
    if write:
        inputs = [
            NetlistTerminalBinding(
                name="Debug",
                type="Boolean",
                net=NodeTerminal("5", "a", 0),
                lv_type=_BOOLEAN,
                index=0,
            )
        ]
    else:
        outputs = [
            NetlistOutput(
                net=NodeTerminal("9", "Debug", 0), type="Boolean", lv_type=_BOOLEAN
            )
        ]
    return NetlistInstance(
        uid="9",
        name="Debug",
        occurrence=None,
        inputs=inputs,
        outputs=outputs,
        kind=NetlistInstanceKind.GLOBAL_VARIABLE,
        global_vi="Data.vi",
        access="write" if write else "read",
    )


def _module(node: NetlistInstance) -> NetlistModule:
    return NetlistModule(
        vi_name="T.vi",
        inputs=[],
        outputs=[],
        body=[_source(read=node.access == "write"), node],
    )


def _access(text: str) -> str | None:
    (node,) = [
        n
        for n in reconstruct_module(parse_lvnet(text)).body
        if isinstance(n, NetlistInstance)
        and n.kind is NetlistInstanceKind.GLOBAL_VARIABLE
    ]
    return node.access


def test_a_global_variable_read_is_a_read_in_terse_and_verbose_text() -> None:
    module = _module(_global(write=False))
    for verbose in (True, False):
        text = render_lvnet(module, display_name="T.vi", verbose=verbose)
        assert "      out 'Debug'" in text
        assert _access(text) == "read"
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name="T.vi", verbose=verbose) == text
    verbose_text = render_lvnet(module, display_name="T.vi", verbose=True)
    assert "      out 'Debug'@0 : Boolean" in verbose_text
    assert_lossless(module, reconstruct_module(parse_lvnet(verbose_text)), "T.vi")


def test_a_global_variable_write_is_a_write_in_terse_and_verbose_text() -> None:
    module = _module(_global(write=True))
    for verbose in (True, False):
        text = render_lvnet(module, display_name="T.vi", verbose=verbose)
        assert "      in 'Debug'" in text
        assert _access(text) == "write"
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name="T.vi", verbose=verbose) == text
    terse_text = render_lvnet(module, display_name="T.vi", verbose=False)
    assert "      in 'Debug'@0" not in terse_text
    verbose_text = render_lvnet(module, display_name="T.vi", verbose=True)
    assert_lossless(module, reconstruct_module(parse_lvnet(verbose_text)), "T.vi")
