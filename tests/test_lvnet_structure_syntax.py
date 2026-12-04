"""Synthetic round-trip checks for the lvnet structure syntax (#160, #169,
#176-#181): every form parses back and reconstructs to the same model -- which
node, terminal, tunnel, frame, and wired-versus-default -- not only to the same
bytes. Corpus-backed checks live in ``test_lvnet_identity.py`` /
``test_lvnet_reconstruct.py`` / ``test_lvnet_roundtrip.py``."""

from __future__ import annotations

import pytest

from lvkit.graph.border_kind import BorderKind
from lvkit.graph.interface_order import WiringRequirement
from lvkit.graph.lvnet_handles import control_reference_text
from lvkit.graph.lvnet_parse import LvnetParseError, parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.lvnet_scalar import lvnet_typed_scalar
from lvkit.graph.lvnet_value_write import value_text
from lvkit.graph.models import Constant
from lvkit.graph.netlist import (
    BoundaryOutput,
    ConnectorPane,
    ConnectorPaneTerminal,
    DefaultValue,
    GammaCase,
    GammaMerge,
    MuMerge,
    NetlistBoundaryInput,
    NetlistFeedback,
    NetlistFrame,
    NetlistItem,
    NetlistModule,
    NetlistScope,
    NetRef,
    render_lvnet,
)
from lvkit.graph.netlist_models import (
    CaseSettings,
    ConstantRef,
    ControlRef,
    FeedbackSettings,
    ForLoopSettings,
    FrameOutputDrive,
    LoopCondition,
    ScopeOutput,
    StructureInput,
    StructureTerminal,
    TunnelType,
    WhileLoopSettings,
)
from lvkit.graph.netlist_value import constant_model_value
from lvkit.models import LVType, LVTypeKind

from .test_lvnet_identity import _assert_graph_identity

_BOOLEAN = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Boolean")
_I32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
_DBL = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumFloat64")
_STRINGS = LVType(
    kind=LVTypeKind.ARRAY,
    underlying_type="Array",
    element_type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String"),
)


def _control_ref(name: str) -> ControlRef:
    return ControlRef(name=name, terminal_uid=None)


def _pane(name: str, direction: str, index: int) -> ConnectorPaneTerminal:
    return ConnectorPaneTerminal(
        name=name,
        type="TF",
        direction=direction,
        index=index,
        wiring_requirement=WiringRequirement.UNKNOWN,
        default=None,
        lv_type=_BOOLEAN,
    )


def _module(
    controls: list[str], body: list[NetlistItem] | None = None
) -> NetlistModule:
    """A VI whose Boolean controls each drive an indicator named ``out <i>``."""
    inputs = [
        NetlistBoundaryInput(name=n, type_descriptor="TF", lv_type=_BOOLEAN)
        for n in controls
    ]
    outputs = [
        BoundaryOutput(
            name=f"out {i}",
            type_descriptor="TF",
            source=_control_ref(n),
            lv_type=_BOOLEAN,
        )
        for i, n in enumerate(controls)
    ]
    panes = [_pane(n, "input", i) for i, n in enumerate(controls)] + [
        _pane(f"out {i}", "output", len(controls) + i) for i in range(len(controls))
    ]
    return NetlistModule(
        vi_name="Synthetic.vi",
        inputs=inputs,
        outputs=outputs,
        body=body or [],
        connector_pane=ConnectorPane(pattern_id=None, terminals=panes),
    )


def _round_trip(module: NetlistModule) -> tuple[str, NetlistModule]:
    text = render_lvnet(module, verbose=True)
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert render_lvnet(rebuilt, verbose=True) == text
    return text, rebuilt


_RESERVED_CONTROL_NAMES = [
    "True",
    "False",
    "5",
    "-1.5",
    "NotAPath",
    'Path("x")',
    "default",
    "?",
    "read x",
    "condition",
    "tunnel t",
    "shift-register s",
    "(default TF)",
    "case_951::out1",
    "loop_146::i",
    "fb0",
    "a::b",
    "case x",
    "constant c",
]


@pytest.mark.parametrize("name", _RESERVED_CONTROL_NAMES)
def test_a_control_named_like_a_reserved_form_is_its_own_net(name: str) -> None:
    """A control named like a literal or reserved form is a `front-panel::` reference
    to its quoted label, and the indicator it drives resolves back to that
    control, not to a literal."""
    module = _module([name])
    text, rebuilt = _round_trip(module)
    assert f"= {control_reference_text(name, None)}" in text
    source = rebuilt.outputs[0].source
    assert source is not None
    assert isinstance(source, ControlRef) and source.name == name
    assert rebuilt.inputs[0].name == name


def test_all_reserved_names_together_keep_their_own_indicator() -> None:
    module = _module(_RESERVED_CONTROL_NAMES)
    _, rebuilt = _round_trip(module)
    assert [o.source.name for o in rebuilt.outputs if o.source] == (  # type: ignore[union-attr]
        _RESERVED_CONTROL_NAMES
    )


def test_boolean_and_numeric_text_is_read_back_by_its_type() -> None:
    assert lvnet_typed_scalar("True", _BOOLEAN) is True
    assert lvnet_typed_scalar("False", _BOOLEAN) is False
    assert lvnet_typed_scalar("-1", _I32) == -1
    assert lvnet_typed_scalar("hello", None) == "hello"
    assert lvnet_typed_scalar("not a number", _I32) == "not a number"


def test_a_boolean_constant_renders_as_a_boolean_not_a_string() -> None:
    const = Constant(id="vi::5", value="True", lv_type=_BOOLEAN)
    assert value_text(constant_model_value(const), const.lv_type) == "True"
    off = Constant(id="vi::6", value="False", lv_type=_BOOLEAN)
    assert value_text(constant_model_value(off), off.lv_type) == "False"


# ---------------------------------------------------------------------------
# Loops: conditional terminal, count wire, uninitialized registers (#178)
# ---------------------------------------------------------------------------


def _loop(
    uid: str,
    kind: str,
    *,
    mode: LoopCondition | None,
    selector: NetRef | None = None,
    count: NetRef | None = None,
    outputs: list[ScopeOutput] | None = None,
) -> NetlistScope:
    return NetlistScope(
        uid=uid,
        kind=kind,
        selector=selector,
        frames=[NetlistFrame(label="", value="", is_default=False, body=[])],
        outputs=outputs or [],
        settings=(
            WhileLoopSettings(stop=mode)
            if kind == "while" and mode is not None
            else ForLoopSettings(stop=mode)
        ),
        count=count,
    )


def _identity_round_trip(module: NetlistModule) -> tuple[str, NetlistModule]:
    text, rebuilt = _round_trip(module)
    _assert_graph_identity(module, rebuilt, "synthetic")
    return text, rebuilt


@pytest.mark.parametrize(
    "mode", [LoopCondition.STOP_IF_TRUE, LoopCondition.CONTINUE_IF_TRUE]
)
def test_a_while_loop_header_says_how_its_condition_reads(mode: LoopCondition) -> None:
    loop = _loop("43", "while", mode=mode, selector=_control_ref("stop"))
    text, rebuilt = _identity_round_trip(_module(["stop"], [loop]))
    assert f"while-loop (stop={mode.value}) (id 43) :" in text
    assert "loop_43::condition = front-panel::'stop'" in text
    scope = rebuilt.body[0]
    assert isinstance(scope, NetlistScope)
    assert scope.settings == WhileLoopSettings(stop=mode)
    assert isinstance(scope.selector, ControlRef) and scope.selector.name == "stop"


def test_a_for_loop_without_a_conditional_terminal_has_no_setting() -> None:
    loop = _loop("7", "for", mode=None, count=_control_ref("n"))
    text, rebuilt = _identity_round_trip(_module(["n"], [loop]))
    assert "for-loop (id 7) :" in text
    assert "loop_7::N = front-panel::'n'" in text
    assert "condition" not in text
    scope = rebuilt.body[0]
    assert isinstance(scope, NetlistScope)
    assert scope.settings == ForLoopSettings() and scope.selector is None
    assert isinstance(scope.count, ControlRef) and scope.count.name == "n"


def test_a_for_loop_with_a_conditional_terminal_carries_the_setting() -> None:
    loop = _loop(
        "8",
        "for",
        mode=LoopCondition.STOP_IF_TRUE,
        selector=_control_ref("done"),
        count=_control_ref("n"),
    )
    text, rebuilt = _identity_round_trip(_module(["n", "done"], [loop]))
    assert "for-loop (stop=if-true) (id 8) :" in text
    scope = rebuilt.body[0]
    assert isinstance(scope, NetlistScope)
    assert scope.settings == ForLoopSettings(stop=LoopCondition.STOP_IF_TRUE)
    assert scope.count is not None and scope.selector is not None


def test_an_unwired_conditional_terminal_is_a_visible_gap() -> None:
    loop = _loop("9", "while", mode=LoopCondition.STOP_IF_TRUE, selector=None)
    text, rebuilt = _identity_round_trip(_module([], [loop]))
    assert "loop_9::condition = ?" in text
    scope = rebuilt.body[0]
    assert isinstance(scope, NetlistScope)
    assert scope.selector is None
    assert scope.settings == WhileLoopSettings(stop=LoopCondition.STOP_IF_TRUE)


def test_a_terse_loop_still_recovers_its_uid_from_its_lines() -> None:
    loop = _loop("43", "while", mode=LoopCondition.STOP_IF_TRUE)
    module = _module([], [loop])
    text = render_lvnet(module)  # terse: no "(id 43)"
    assert "(id 43)" not in text
    scope = reconstruct_module(parse_lvnet(text)).body[0]
    assert isinstance(scope, NetlistScope) and scope.uid == "43"


def test_loop_header_errors_are_loud() -> None:
    base = "vi V.vi :\n  block-diagram :\n"
    with pytest.raises(LvnetParseError):
        parse_lvnet(base + "    while-loop :\n")
    with pytest.raises(LvnetParseError):
        parse_lvnet(base + "    while-loop (sometimes) :\n")


def _shift(
    init: NetRef | DefaultValue,
    each: NetRef | None,
    lv_type: LVType | None = None,
) -> MuMerge:
    net = StructureTerminal("5", BorderKind.SHIFT_REGISTER, 0)
    return MuMerge(
        net=net, init=init, recur=each, tunnel_type=TunnelType(lv_type=lv_type)
    )


def test_an_uninitialized_shift_register_has_no_init_line() -> None:
    loop = _loop(
        "5",
        "while",
        mode=LoopCondition.STOP_IF_TRUE,
        outputs=[
            _shift(
                DefaultValue("[]", "[String]", _STRINGS), _control_ref("x"), _STRINGS
            )
        ],
    )
    text, rebuilt = _identity_round_trip(_module(["x"], [loop]))
    header = (
        "shift-register loop_5::shift0 : Array{String, dimensions=?} "
        "(initialized=False) :"
    )
    assert header in text
    assert "init =" not in text
    assert "each = front-panel::'x'" in text
    scope = rebuilt.body[0]
    assert isinstance(scope, NetlistScope)
    register = scope.outputs[0]
    assert isinstance(register, MuMerge) and isinstance(register.init, DefaultValue)


def test_an_initialized_shift_register_keeps_its_init_line() -> None:
    loop = _loop(
        "5",
        "while",
        mode=LoopCondition.STOP_IF_TRUE,
        outputs=[_shift(_control_ref("seed"), _control_ref("x"))],
    )
    text, rebuilt = _identity_round_trip(_module(["seed", "x"], [loop]))
    assert "shift-register loop_5::shift0 :" in text
    assert "init = front-panel::'seed'" in text
    scope = rebuilt.body[0]
    assert isinstance(scope, NetlistScope)
    register = scope.outputs[0]
    assert isinstance(register, MuMerge) and isinstance(register.init, ControlRef)


def test_an_uninitialized_register_with_an_init_line_is_a_parse_error() -> None:
    text = (
        "vi V.vi :\n  block-diagram :\n"
        "    while-loop (stop=if-true) :\n"
        "      loop_1::condition = ?\n"
        "      shift-register loop_1::shift0 (initialized=False) :\n"
        "        init = 0\n"
    )
    with pytest.raises(LvnetParseError):
        parse_lvnet(text)


def test_an_initialized_register_without_an_init_line_is_a_parse_error() -> None:
    text = (
        "vi V.vi :\n  block-diagram :\n"
        "    while-loop (stop=if-true) :\n"
        "      loop_1::condition = ?\n"
        "      shift-register loop_1::shift0 :\n"
        "        each = 1\n"
    )
    with pytest.raises(LvnetParseError):
        parse_lvnet(text)


@pytest.mark.parametrize("uninitialized", [True, False])
def test_a_feedback_node_marks_an_unwired_initializer(uninitialized: bool) -> None:
    feedback = NetlistFeedback(
        uid="12",
        net="fb0",
        init=(
            DefaultValue("0.0", "DBL", _DBL) if uninitialized else _control_ref("seed")
        ),
        recur=_control_ref("x"),
        settings=FeedbackSettings(delay=1, initialized=not uninitialized),
    )
    text, rebuilt = _identity_round_trip(_module(["seed", "x"], [feedback]))
    header = "feedback-node fb0 : DBL (delay=1, initialized=False) :"
    if uninitialized:
        assert header in text and "init =" not in text
    else:
        assert "feedback-node fb0 (delay=1) :" in text
        assert "init = front-panel::'seed'" in text
    rebuilt_fb = rebuilt.body[0]
    assert isinstance(rebuilt_fb, NetlistFeedback)
    assert isinstance(rebuilt_fb.init, DefaultValue) is uninitialized


# ---------------------------------------------------------------------------
# Frame outputs, defaults at drive positions, structure inputs (#179)
# ---------------------------------------------------------------------------


def _frames(*labels: str, values: list[str] | None = None) -> list[NetlistFrame]:
    return [
        NetlistFrame(
            label=label, value=(values or list(labels))[i], is_default=False, body=[]
        )
        for i, label in enumerate(labels)
    ]


def test_every_unwired_drive_position_says_unwired() -> None:
    """A case output left unwired in one frame is ``unwired``, never a bare
    ``False`` that reads as a wired constant; the reconstruction keeps it
    unwired."""
    frames = _frames("A", "B")
    for frame in frames:
        frame.values = (frame.label,)
    wired_false = ConstantRef(constant_uid=None, value="False", lv_type=_BOOLEAN)
    merge = GammaMerge(
        net=StructureTerminal("5", BorderKind.CASE_OUTPUT, 0),
        selector=None,
        cases=[
            GammaCase("A", wired_false, 0),
            GammaCase("B", DefaultValue("False", "TF", _BOOLEAN), 1),
        ],
        tunnel_type=TunnelType(lv_type=_BOOLEAN),
    )
    scope = NetlistScope(
        uid="5",
        kind="case",
        settings=CaseSettings(),
        selector=_control_ref("sel"),
        frames=frames,
        outputs=[merge],
    )
    text, rebuilt = _identity_round_trip(_module(["sel"], [scope]))
    assert "case_5::out0 = False" in text
    assert "case_5::out0 unwired" in text
    out = rebuilt.body[0].outputs[0]  # type: ignore[union-attr]
    assert isinstance(out, GammaMerge)
    assert isinstance(out.cases[0].source, ConstantRef)
    assert isinstance(out.cases[1].source, DefaultValue)


def test_event_frames_drive_their_tunnels_and_the_dynamic_pair() -> None:
    labels = ["[0] Timeout", '[1] "stop": Value Change']
    frames = _frames(*labels)
    out0 = GammaMerge(
        net=StructureTerminal("70", BorderKind.FRAME_OUTPUT, 0),
        selector=None,
        cases=[
            GammaCase(labels[0], DefaultValue("False", "TF", _BOOLEAN), 0),
            GammaCase(labels[1], _control_ref("v"), 1),
        ],
        tunnel_type=TunnelType(lv_type=_BOOLEAN),
    )
    dynamic = FrameOutputDrive(
        net=StructureTerminal("70", BorderKind.EVENT_DYNAMIC, None),
        frame=labels[1],
        value=_control_ref("w"),
        position=1,
    )
    scope = NetlistScope(
        uid="70",
        kind="event",
        selector=None,
        frames=frames,
        outputs=[out0, dynamic],
        inputs=[
            StructureInput(
                StructureTerminal("70", BorderKind.EVENT_TIMEOUT, None),
                _control_ref("t"),
            ),
            StructureInput(
                StructureTerminal("70", BorderKind.EVENT_DYNAMIC, None),
                _control_ref("d"),
            ),
        ],
    )
    text, rebuilt = _identity_round_trip(_module(["v", "w", "t", "d"], [scope]))
    assert 'frame "[1] \\"stop\\": Value Change" :' in text
    assert text.index("event_70::timeout = front-panel::'t'") < text.index("frame ")
    assert "event_70::dynamic = front-panel::'d'" in text
    assert "event_70::out0 unwired" in text
    assert text.count("event_70::dynamic = ") == 2
    event = rebuilt.body[0]
    assert isinstance(event, NetlistScope)
    assert [f.label for f in event.frames] == labels
    assert not any(
        isinstance(o, GammaMerge) and o.net.kind is BorderKind.EVENT_DYNAMIC
        for o in event.outputs
    )


def test_a_sequence_drives_a_tunnel_only_in_the_frame_that_wires_it() -> None:
    frames = _frames("0", "1")
    scope = NetlistScope(
        uid="9",
        kind="sequence",
        selector=None,
        frames=frames,
        outputs=[
            FrameOutputDrive(
                StructureTerminal("9", BorderKind.FRAME_OUTPUT, 0),
                "1",
                _control_ref("v"),
                1,
            )
        ],
        inputs=[
            StructureInput(
                StructureTerminal("9", BorderKind.STRUCTURE_INPUT, 0), _control_ref("u")
            )
        ],
        sequence_is_flat=True,
    )
    text, rebuilt = _identity_round_trip(_module(["u", "v"], [scope]))
    assert "sequence_9::in0 = front-panel::'u'" in text
    assert text.count("sequence_9::out0 = front-panel::'v'") == 1
    assert text.index("frame [1]") < text.index("sequence_9::out0 = front-panel::'v'")
    rebuilt_scope = rebuilt.body[0]
    assert isinstance(rebuilt_scope, NetlistScope)
    assert [type(o).__name__ for o in rebuilt_scope.outputs] == ["FrameOutputDrive"]
