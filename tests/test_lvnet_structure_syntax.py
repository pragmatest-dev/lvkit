"""Synthetic round-trip checks for the lvnet structure syntax (#160, #169,
#176-#181): every form parses back and reconstructs to the same model -- which
node, terminal, tunnel, frame, and wired-versus-default -- not only to the same
bytes. Corpus-backed checks live in ``test_lvnet_identity.py`` /
``test_lvnet_reconstruct.py`` / ``test_lvnet_roundtrip.py``."""

from __future__ import annotations

from dataclasses import replace

import pytest

from lvkit.graph.border_kind import BorderKind
from lvkit.graph.interface_order import WiringRequirement
from lvkit.graph.lvnet_handles import control_reference_text
from lvkit.graph.lvnet_parse import LvnetParseError, parse_lvnet
from lvkit.graph.lvnet_reconstruct import LvnetReconstructError, reconstruct_module
from lvkit.graph.lvnet_reconstruct_common import unwired_default
from lvkit.graph.lvnet_scalar import lvnet_typed_scalar
from lvkit.graph.lvnet_value_write import value_text
from lvkit.graph.models import Constant
from lvkit.graph.netlist import (
    BoundaryOutput,
    CaseMatch,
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
from lvkit.graph.netlist_events import (
    ApplicationEventSource,
    FrontPanelEventSource,
    NetlistEvent,
)
from lvkit.graph.netlist_models import (
    CaseSettings,
    ConstantRef,
    ControlRef,
    FeedbackSettings,
    ForLoopSettings,
    FrameOutputDrive,
    LoopCondition,
    ScopeKind,
    ScopeOutput,
    ScopeTerminal,
    ScopeTerminalSide,
    StructureTerminal,
    TunnelType,
    WhileLoopSettings,
)
from lvkit.graph.netlist_value import constant_model_value
from lvkit.models import LVType, LVTypeKind, TerminalDirection

from .test_lvnet_identity import _assert_graph_identity

_BOOLEAN = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Boolean")
_I32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
_DBL = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumFloat64")
_STRING = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String")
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
        direction=TerminalDirection(direction),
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
        NetlistBoundaryInput(name=n, lv_type=_BOOLEAN)
        for n in controls
    ]
    outputs = [
        BoundaryOutput(
            name=f"out {i}",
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
    "case-structure#951::out1",
    "for-loop#146::i",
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


def _iteration(uid: str) -> ScopeTerminal:
    return ScopeTerminal(
        net=StructureTerminal(uid, BorderKind.ITERATION, None),
        direction=ScopeTerminalSide.OUT,
        declared=TunnelType(_I32),
    )


def _loop(
    uid: str,
    kind: str,
    *,
    mode: LoopCondition | None,
    selector: NetRef | None = None,
    count: NetRef | None = None,
    outputs: list[ScopeOutput] | None = None,
    registers: list[ScopeTerminal] | None = None,
) -> NetlistScope:
    terminals: list[ScopeTerminal] = []
    if kind == "for":
        terminals.append(
            ScopeTerminal(
                net=StructureTerminal(uid, BorderKind.COUNT, None),
                direction=ScopeTerminalSide.IN,
                declared=TunnelType(_I32),
                source=count or unwired_default("unwired", _I32),
            )
        )
    if mode is not None or kind == "while":
        terminals.append(
            ScopeTerminal(
                net=StructureTerminal(uid, BorderKind.CONDITION, None),
                direction=ScopeTerminalSide.IN,
                declared=TunnelType(_BOOLEAN),
            )
        )
    terminals.append(_iteration(uid))
    terminals.extend(registers or [])
    return NetlistScope(
        uid=uid,
        kind=ScopeKind(kind),
        terminals=terminals,
        condition=selector,
        frames=[NetlistFrame(is_default=False, body=[])],
        outputs=outputs or [],
        settings=(
            WhileLoopSettings(stop=mode)
            if kind == "while" and mode is not None
            else ForLoopSettings(stop=mode)
        ),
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
    assert f"while-loop#43 with (stop={mode.value}):" in text
    assert "while-loop#43::condition = front-panel::'stop'" in text
    scope = rebuilt.body[0]
    assert isinstance(scope, NetlistScope)
    assert scope.settings == WhileLoopSettings(stop=mode)
    assert isinstance(scope.condition, ControlRef) and scope.condition.name == "stop"


def test_a_for_loop_without_a_conditional_terminal_has_no_setting() -> None:
    loop = _loop("7", "for", mode=None, count=_control_ref("n"))
    text, rebuilt = _identity_round_trip(_module(["n"], [loop]))
    assert "for-loop#7:" in text
    assert "in N : I32 = front-panel::'n'" in text
    assert "condition" not in text
    scope = rebuilt.body[0]
    assert isinstance(scope, NetlistScope)
    assert scope.settings == ForLoopSettings() and scope.condition is None
    (count,) = [t for t in scope.terminals if t.net.kind is BorderKind.COUNT]
    assert isinstance(count.source, ControlRef) and count.source.name == "n"


def test_a_for_loop_with_a_conditional_terminal_carries_the_setting() -> None:
    loop = _loop(
        "8",
        "for",
        mode=LoopCondition.STOP_IF_TRUE,
        selector=_control_ref("done"),
        count=_control_ref("n"),
    )
    text, rebuilt = _identity_round_trip(_module(["n", "done"], [loop]))
    assert "for-loop#8 with (stop=if-true):" in text
    scope = rebuilt.body[0]
    assert isinstance(scope, NetlistScope)
    assert scope.settings == ForLoopSettings(stop=LoopCondition.STOP_IF_TRUE)
    kinds = [t.net.kind for t in scope.terminals]
    assert kinds == [BorderKind.COUNT, BorderKind.CONDITION, BorderKind.ITERATION]
    assert scope.condition is not None


def test_an_unwired_conditional_terminal_is_a_visible_gap() -> None:
    loop = _loop("9", "while", mode=LoopCondition.STOP_IF_TRUE, selector=None)
    text, rebuilt = _identity_round_trip(_module([], [loop]))
    assert "while-loop#9::condition unwired" in text
    scope = rebuilt.body[0]
    assert isinstance(scope, NetlistScope)
    assert scope.condition is None
    assert scope.settings == WhileLoopSettings(stop=LoopCondition.STOP_IF_TRUE)


def test_a_terse_loop_keeps_its_uid_in_its_handle() -> None:
    loop = _loop("43", "while", mode=LoopCondition.STOP_IF_TRUE)
    module = _module([], [loop])
    text = render_lvnet(module)
    assert "while-loop#43 with (stop=if-true):" in text
    scope = reconstruct_module(parse_lvnet(text)).body[0]
    assert isinstance(scope, NetlistScope) and scope.uid == "43"


def test_loop_header_errors_are_loud() -> None:
    base = "vi 'V.vi':\n  block-diagram:\n"
    with pytest.raises(LvnetParseError):
        parse_lvnet(base + "    while-loop:\n")
    with pytest.raises(LvnetParseError):
        parse_lvnet(base + "    while-loop#1 (sometimes):\n")


def _shift(
    init: NetRef | DefaultValue,
    each: NetRef | None,
    lv_type: LVType | None = None,
) -> tuple[ScopeTerminal, MuMerge]:
    net = StructureTerminal("5", BorderKind.SHIFT_REGISTER, 0)
    register = ScopeTerminal(
        net=net,
        direction=ScopeTerminalSide.IN,
        declared=TunnelType(lv_type or _I32),
        source=init,
    )
    return register, MuMerge(net=net, recur=each)


def test_an_uninitialized_shift_register_is_unwired() -> None:
    register, merge = _shift(
        DefaultValue([], _STRINGS), _control_ref("x"), _STRINGS
    )
    loop = _loop(
        "5",
        "while",
        mode=LoopCondition.STOP_IF_TRUE,
        outputs=[merge],
        registers=[register],
    )
    text, rebuilt = _identity_round_trip(_module(["x"], [loop]))
    assert (
        "shift-register shift0 : Array{String, dimensions=?} unwired" in text
    )
    assert "while-loop#5::shift0-next = front-panel::'x'" in text
    scope = rebuilt.body[0]
    assert isinstance(scope, NetlistScope)
    (read,) = [t for t in scope.terminals if t.net.kind is BorderKind.SHIFT_REGISTER]
    assert isinstance(read.source, DefaultValue)


def test_an_initialized_shift_register_keeps_its_source() -> None:
    register, merge = _shift(_control_ref("seed"), _control_ref("x"))
    loop = _loop(
        "5",
        "while",
        mode=LoopCondition.STOP_IF_TRUE,
        outputs=[merge],
        registers=[register],
    )
    text, rebuilt = _identity_round_trip(_module(["seed", "x"], [loop]))
    assert "shift-register shift0 : I32 = front-panel::'seed'" in text
    scope = rebuilt.body[0]
    assert isinstance(scope, NetlistScope)
    (read,) = [t for t in scope.terminals if t.net.kind is BorderKind.SHIFT_REGISTER]
    assert isinstance(read.source, ControlRef)


def test_a_shift_register_line_without_a_source_is_a_parse_error() -> None:
    text = (
        "vi 'V.vi':\n  block-diagram:\n"
        "    while-loop#1 with (stop=if-true):\n"
        "      in condition : Boolean\n"
        "      shift-register shift0 : I32\n"
        "      while-loop#1::condition unwired\n"
    )
    with pytest.raises(LvnetReconstructError):
        reconstruct_module(parse_lvnet(text))


@pytest.mark.parametrize("uninitialized", [True, False])
def test_a_feedback_node_marks_an_unwired_initializer(uninitialized: bool) -> None:
    feedback = NetlistFeedback(
        uid="12",
        init=(
            DefaultValue("0.0", _DBL) if uninitialized else _control_ref("seed")
        ),
        recur=_control_ref("x"),
        settings=FeedbackSettings(delay=1),
        lv_type=_DBL,
    )
    text, rebuilt = _identity_round_trip(_module(["seed", "x"], [feedback]))
    assert "feedback-node#12 : DBL with (delay=1)" in text
    if uninitialized:
        assert "feedback-node#12::init unwired" in text
    else:
        assert "feedback-node#12::init = front-panel::'seed'" in text
    rebuilt_fb = rebuilt.body[0]
    assert isinstance(rebuilt_fb, NetlistFeedback)
    assert isinstance(rebuilt_fb.init, DefaultValue) is uninitialized


# ---------------------------------------------------------------------------
# Frame outputs, defaults at drive positions, structure inputs (#179)
# ---------------------------------------------------------------------------


def _frames(*strings: str) -> list[NetlistFrame]:
    """Case frames each matching one string."""
    return [
        NetlistFrame(is_default=False, body=[], matches=(CaseMatch(s),))
        for s in strings
    ]


def _indexed_frames(count: int) -> list[NetlistFrame]:
    return [NetlistFrame(index=i, is_default=False, body=[]) for i in range(count)]


def test_every_unwired_drive_position_says_unwired() -> None:
    """A case output left unwired in one frame is ``unwired``, never a bare
    ``False`` that reads as a wired constant; the reconstruction keeps it
    unwired."""
    frames = _frames("A", "B")
    wired_false = ConstantRef(constant_uid=None, value="False", lv_type=_BOOLEAN)
    merge = GammaMerge(
        net=StructureTerminal("5", BorderKind.CASE_OUTPUT, 0),
        selector=_control_ref("sel"),
        cases=[
            GammaCase(wired_false, 0),
            GammaCase(DefaultValue("False", _BOOLEAN), 1),
        ],
    )
    scope = NetlistScope(
        uid="5",
        kind=ScopeKind.CASE,
        settings=CaseSettings(),
        terminals=[
            ScopeTerminal(
                net=StructureTerminal("5", BorderKind.SELECTOR, None),
                direction=ScopeTerminalSide.IN,
                declared=TunnelType(_STRING),
                source=_control_ref("sel"),
            ),
            ScopeTerminal(
                net=StructureTerminal("5", BorderKind.CASE_OUTPUT, 0),
                direction=ScopeTerminalSide.OUT,
                declared=TunnelType(_BOOLEAN),
            ),
        ],
        frames=frames,
        outputs=[merge],
    )
    text, rebuilt = _identity_round_trip(_module(["sel"], [scope]))
    assert "case-structure#5::out0 = False" in text
    assert "case-structure#5::out0 unwired" in text
    out = rebuilt.body[0].outputs[0]  # type: ignore[union-attr]
    assert isinstance(out, GammaMerge)
    assert isinstance(out.cases[0].source, ConstantRef)
    assert isinstance(out.cases[1].source, DefaultValue)


def test_event_frames_drive_their_tunnels_and_the_dynamic_pair() -> None:
    frames = _indexed_frames(2)
    frames[0].events = [NetlistEvent(ApplicationEventSource(), 0x40000001)]
    frames[1].events = [NetlistEvent(FrontPanelEventSource("stop", "9"), 0x40000002)]
    out0 = GammaMerge(
        net=StructureTerminal("70", BorderKind.FRAME_OUTPUT, 0),
        selector=None,
        cases=[
            GammaCase(DefaultValue("False", _BOOLEAN), 0),
            GammaCase(_control_ref("v"), 1),
        ],
    )
    dynamic = FrameOutputDrive(
        net=StructureTerminal("70", BorderKind.EVENT_DYNAMIC, None),
        value=_control_ref("w"),
        position=1,
    )
    scope = NetlistScope(
        uid="70",
        kind=ScopeKind.EVENT,
        frames=frames,
        outputs=[out0, dynamic],
        terminals=[
            ScopeTerminal(
                net=StructureTerminal("70", BorderKind.EVENT_TIMEOUT, None),
                direction=ScopeTerminalSide.IN,
                declared=TunnelType(_I32),
                source=_control_ref("t"),
            ),
            ScopeTerminal(
                net=StructureTerminal("70", BorderKind.EVENT_DYNAMIC, None),
                direction=ScopeTerminalSide.IN,
                declared=TunnelType(_BOOLEAN),
                source=_control_ref("d"),
            ),
            ScopeTerminal(
                net=StructureTerminal("70", BorderKind.FRAME_OUTPUT, 0),
                direction=ScopeTerminalSide.OUT,
                declared=TunnelType(_BOOLEAN),
            ),
        ],
    )
    module = _module(["v", "w", "t", "d", "stop"], [scope])

    def with_uid(terminal):  # type: ignore[no-untyped-def]
        return (
            replace(terminal, terminal_uid="9") if terminal.name == "stop" else terminal
        )

    module = replace(
        module,
        inputs=[with_uid(t) for t in module.inputs],
        connector_pane=replace(
            module.connector_pane,
            terminals=[with_uid(t) for t in module.connector_pane.terminals],
        ),
        outputs=[
            replace(o, source=ControlRef(name="stop", terminal_uid="9"))
            if isinstance(o.source, ControlRef) and o.source.name == "stop"
            else o
            for o in module.outputs
        ],
    )
    text, rebuilt = _identity_round_trip(module)
    assert "case front-panel::'stop' 'Value Change':" in text
    assert text.index("in timeout : I32 = front-panel::'t'") < text.index("case ")
    assert "in dynamic : Boolean = front-panel::'d'" in text
    assert "event-structure#70::out0 unwired" in text
    assert text.count("event-structure#70::dynamic = ") == 1
    event = rebuilt.body[0]
    assert isinstance(event, NetlistScope)
    assert [f.index for f in event.frames] == [0, 1]
    assert [f.events for f in event.frames] == [f.events for f in frames]
    assert not any(
        isinstance(o, GammaMerge) and o.net.kind is BorderKind.EVENT_DYNAMIC
        for o in event.outputs
    )


def test_a_sequence_drives_a_tunnel_only_in_the_frame_that_wires_it() -> None:
    frames = _indexed_frames(2)
    scope = NetlistScope(
        uid="9",
        kind=ScopeKind.SEQUENCE,
        terminals=[
            ScopeTerminal(
                net=StructureTerminal("9", BorderKind.STRUCTURE_INPUT, 0),
                direction=ScopeTerminalSide.IN,
                declared=TunnelType(_BOOLEAN),
                source=_control_ref("u"),
            ),
            ScopeTerminal(
                net=StructureTerminal("9", BorderKind.FRAME_OUTPUT, 0),
                direction=ScopeTerminalSide.OUT,
                declared=TunnelType(_BOOLEAN),
            ),
        ],
        frames=frames,
        outputs=[
            FrameOutputDrive(
                StructureTerminal("9", BorderKind.FRAME_OUTPUT, 0),
                _control_ref("v"),
                1,
            )
        ],
        sequence_is_flat=True,
    )
    text, rebuilt = _identity_round_trip(_module(["u", "v"], [scope]))
    assert "tunnel in0 : Boolean = front-panel::'u'" in text
    assert text.count("flat-sequence#9::out0 = front-panel::'v'") == 1
    assert text.index("frame 1") < text.index(
        "flat-sequence#9::out0 = front-panel::'v'"
    )
    rebuilt_scope = rebuilt.body[0]
    assert isinstance(rebuilt_scope, NetlistScope)
    assert [type(o).__name__ for o in rebuilt_scope.outputs] == ["FrameOutputDrive"]
