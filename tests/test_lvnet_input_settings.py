"""An input wired through the "Not" bubble is the setting ``inverted=True`` on its
line (spec §3), alone or with its inline constant's settings; an unwired input its
callee requires wired is ``required unwired`` (spec §5). One tiny model per case,
in both modes and read back to the same model."""

from __future__ import annotations

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import render_lvnet
from lvkit.graph.netlist_models import (
    ConstantRef,
    DefaultValue,
    NetlistInstance,
    NetlistModule,
    NetlistOutput,
    NetlistTerminalBinding,
    NodeTerminal,
    UnknownDefault,
)
from lvkit.models import LVType, LVTypeKind
from tests.lvnet_lossless import assert_lossless

_BOOLEAN = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Boolean")


def _source(read: bool = True) -> NetlistInstance:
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
    )


def _binding(
    net: NodeTerminal | ConstantRef | None, *, inverted: bool = False, required=False
) -> NetlistTerminalBinding:
    return NetlistTerminalBinding(
        name="x",
        type="Boolean",
        net=net,
        default=(
            None
            if net is not None
            else DefaultValue(UnknownDefault.UNKNOWN, "TF", _BOOLEAN)
        ),
        inverted=inverted,
        required=required,
        lv_type=_BOOLEAN,
        index=1,
    )


def _module(binding: NetlistTerminalBinding) -> NetlistModule:
    call = NetlistInstance(
        uid="10",
        name="Not Used",
        occurrence=None,
        inputs=[binding],
        outputs=[],
    )
    source = _source(isinstance(binding.net, NodeTerminal))
    return NetlistModule(vi_name="T.vi", inputs=[], outputs=[], body=[source, call])


def _round_trip(module: NetlistModule) -> None:
    for verbose in (True, False):
        text = render_lvnet(module, display_name="T.vi", verbose=verbose)
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name="T.vi", verbose=verbose) == text
    text = render_lvnet(module, display_name="T.vi", verbose=True)
    assert_lossless(module, reconstruct_module(parse_lvnet(text)), "T.vi")


def test_an_inverted_input_is_the_setting_inverted() -> None:
    module = _module(_binding(NodeTerminal("5", "a", 0), inverted=True))
    text = render_lvnet(module, display_name="T.vi")
    assert "in 'x'@1 : Boolean with (inverted=True) = 'Source'#5::'a'" in text
    assert "; inverted" not in text
    _round_trip(module)


def test_an_inverted_input_wired_to_a_constant_has_one_group() -> None:
    constant = ConstantRef(
        constant_uid="77", value="True", lv_type=_BOOLEAN, label="flag"
    )
    module = _module(_binding(constant, inverted=True))
    verbose = render_lvnet(module, display_name="T.vi", verbose=True)
    assert (
        "in 'x'@1 : Boolean with (inverted=True, constant=#77, constant-label=\"flag\")"
        " = True"
    ) in verbose
    terse = render_lvnet(module, display_name="T.vi")
    assert "in 'x'@1 : Boolean with (inverted=True) = True" in terse
    _round_trip(module)


def test_a_required_input_left_unwired_says_so() -> None:
    module = _module(_binding(None, required=True))
    text = render_lvnet(module, display_name="T.vi")
    assert "in 'x'@1 : Boolean required unwired" in text
    _round_trip(module)


def test_an_optional_input_left_unwired_is_just_unwired() -> None:
    module = _module(_binding(None))
    text = render_lvnet(module, display_name="T.vi")
    assert "in 'x'@1 : Boolean unwired" in text
    assert "required" not in text
    _round_trip(module)
