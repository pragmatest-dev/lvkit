"""A control or indicator of the VI's own front panel is one line in `front-panel:`
and `front-panel::'<label>'` wherever a wire reads or drives it (spec §3, §5, §9).

Each case is a tiny module built by hand, rendered terse and verbose (the same text:
the front-panel line has no verbose-only part yet), read back and compared field by
field with `assert_lossless`."""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from lvkit.graph.interface_order import WiringRequirement
from lvkit.graph.lvnet_front_panel_line import (
    disabled_state_of,
    front_panel_line_text,
    front_panel_settings,
    mechanical_action_of,
    pane_fields,
    read_front_panel_line,
)
from lvkit.graph.lvnet_handles import control_reference_text, read_control_reference
from lvkit.graph.lvnet_parse import LvnetParseError, parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.lvnet_reconstruct_common import LvnetReconstructError
from lvkit.graph.netlist import render_lvnet
from lvkit.graph.netlist_build import _pane_terminal
from lvkit.graph.netlist_models import (
    BoundaryOutput,
    ConnectorPane,
    ConnectorPaneTerminal,
    ControlRef,
    DefaultValue,
    DisabledState,
    FrontPanelSettings,
    MechanicalAction,
    NetlistBoundaryInput,
    NetlistInstance,
    NetlistInstanceKind,
    NetlistModule,
    NetlistOutput,
    NetlistTerminalBinding,
    NodeTerminal,
    UnknownDefault,
)
from lvkit.graph.netlist_value import pane_type_default
from lvkit.models import FPTerminal, LVType, LVTypeKind, Terminal, TerminalDirection
from tests.lvnet_lossless import assert_lossless

_I32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
_STRING = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String")


# A pane built without a ``default`` holds its type's own default.
_TYPE_DEFAULT = object()


def _pane(
    name: str,
    direction: str,
    index: int | None,
    *,
    rule: WiringRequirement = WiringRequirement.RECOMMENDED,
    uid: str | None = None,
    lv_type: LVType = _I32,
    type_label: str = "I32",
    default: object = _TYPE_DEFAULT,
    caption: str | None = None,
    caption_visible: bool = False,
    starts_hidden: bool | None = False,
    enable_state: int | None = 0,
    mechanical_action: int | None = 0,
) -> ConnectorPaneTerminal:
    return ConnectorPaneTerminal(
        name=name,
        direction=TerminalDirection(direction),
        index=index,
        wiring_requirement=rule,
        default=pane_type_default(lv_type) if default is _TYPE_DEFAULT else default,
        lv_type=lv_type,
        caption=caption,
        caption_visible=caption_visible,
        starts_hidden=starts_hidden,
        enable_state=disabled_state_of(enable_state),
        mechanical_action=mechanical_action_of(mechanical_action),
        terminal_uid=uid,
        front_panel_uid=None if uid is None else f"9{uid}",
    )


def _node(uid: str, source: ControlRef | None) -> NetlistInstance:
    """A function with one input, wired from ``source``, and one output."""
    return NetlistInstance(
        uid=uid,
        name="Increment",
        occurrence=None,
        inputs=[
            NetlistTerminalBinding(
                name="x",
                net=source,
                default=None
                if source is not None
                else DefaultValue(UnknownDefault.UNKNOWN, _I32),
                lv_type=_I32,
                index=1,
            )
        ],
        outputs=[
            NetlistOutput(
                net=NodeTerminal(node_uid=uid, name="x+1", index=0),
                lv_type=_I32,
                read=False,
            )
        ],
        kind=NetlistInstanceKind.FUNCTION,
        qualified_name="Increment",
    )


def _module(
    panes: list[ConnectorPaneTerminal], *, source: ControlRef | None = None
) -> NetlistModule:
    """The panes, a function reading ``source`` and every indicator driven by it."""
    node = _node("73", source)
    driven = any(p.direction == "output" and p.index is not None for p in panes)
    node.outputs = [replace(o, read=driven) for o in node.outputs]
    drive = NodeTerminal(node_uid="73", name="x+1", index=0)
    inputs = [
        NetlistBoundaryInput(
            name=p.name,
            lv_type=p.lv_type,
            caption=p.caption,
            caption_visible=p.caption_visible,
            terminal_uid=p.terminal_uid,
        )
        for p in panes
        if p.direction == "input" and p.index is not None
    ]
    outputs = [
        BoundaryOutput(
            name=p.name,
            source=drive,
            lv_type=p.lv_type,
            caption=p.caption,
            caption_visible=p.caption_visible,
            terminal_uid=p.terminal_uid,
            front_panel_uid=p.front_panel_uid,
        )
        for p in panes
        if p.direction == "output" and p.index is not None
    ]
    off_pane = [
        BoundaryOutput(
            name=p.name,
            source=None,
            lv_type=p.lv_type,
            caption=p.caption,
            caption_visible=p.caption_visible,
            terminal_uid=p.terminal_uid,
            front_panel_uid=p.front_panel_uid,
        )
        for p in panes
        if p.direction == "output" and p.index is None
    ]
    return NetlistModule(
        vi_name="T.vi",
        inputs=inputs,
        outputs=outputs,
        off_pane_outputs=off_pane,
        body=[node],
        connector_pane=ConnectorPane(pattern_id=None, terminals=panes),
    )


def _views(module: NetlistModule) -> tuple[str, str]:
    """The terse and the verbose text, each read back and compared with the module."""
    texts = []
    for verbose in (False, True):
        text = render_lvnet(module, display_name="T.vi", verbose=verbose)
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name="T.vi", verbose=verbose) == text
        if verbose:
            assert_lossless(module, rebuilt, "T.vi")
        texts.append(text)
    return texts[0], texts[1]


def _same_but_for_node_slots(terse: str, verbose: str) -> None:
    """Terse and verbose are the same text but for the `@k` verbose writes on a
    node's terminal lines."""
    slots = re.compile(r"(?m)^(      (?:in|out) '[^']*')@\d+")
    assert slots.sub(r"\1", verbose) == terse


def _front_panel_lines(text: str) -> list[str]:
    head = text.split("  block-diagram:")[0]
    return [
        x.strip() for x in head.splitlines() if x.strip().startswith(("in ", "out "))
    ]


def _diagram(text: str) -> str:
    return text.split("  block-diagram:\n")[1]


# ---------------------------------------------------------------------------
# The golden shape: a control read by a node, an indicator driven by it
# ---------------------------------------------------------------------------


def test_a_control_is_read_and_an_indicator_driven_by_their_labels() -> None:
    module = _module(
        [
            _pane("Array", "input", 2, rule=WiringRequirement.REQUIRED),
            _pane("Empty Array?", "output", 7),
        ],
        source=ControlRef("Array", None),
    )
    terse, verbose = _views(module)
    _same_but_for_node_slots(terse, verbose)
    assert terse == (
        "vi 'T.vi':\n"
        "  front-panel:\n"
        "    in 'Array'@2 : I32 required\n"
        "    out 'Empty Array?'@7 : I32\n"
        "  block-diagram:\n"
        "    function 'Increment'#73:\n"
        "      out 'x+1' : I32\n"
        "      in 'x' : I32 = front-panel::'Array'\n"
        "    front-panel::'Empty Array?' = 'Increment'#73::'x+1'"
    )


def test_an_indicator_nothing_drives_is_unwired() -> None:
    module = _module([_pane("Out", "output", None, rule=WiringRequirement.UNKNOWN)])
    terse, verbose = _views(module)
    _same_but_for_node_slots(terse, verbose)
    assert _diagram(terse).splitlines()[-1] == "    front-panel::'Out' unwired"


# ---------------------------------------------------------------------------
# #u: written on the whole front panel, both directions, both modes
# ---------------------------------------------------------------------------


def test_a_shared_label_names_its_terminal_in_both_modes() -> None:
    module = _module(
        [
            _pane("Rate", "input", 1, uid="5020"),
            _pane("Rate", "output", 2, uid="5030"),
            _pane("Other", "input", 3, uid="5040"),
        ],
        source=ControlRef("Rate", "5020", "95020"),
    )
    terse, verbose = _views(module)
    assert _front_panel_lines(terse) == [
        "in 'Rate'#95020@1 : I32",
        "out 'Rate'#95030@2 : I32",
        "in 'Other'@3 : I32",
    ]
    assert _front_panel_lines(verbose) == [
        "in 'Rate'#95020@1 : I32 with (terminal=#5020)",
        "out 'Rate'#95030@2 : I32 with (terminal=#5030)",
        "in 'Other'#95040@3 : I32 with (terminal=#5040)",
    ]
    assert "in 'x' : I32 = front-panel::'Rate'#95020" in terse
    assert _diagram(terse).splitlines()[-1] == (
        "    front-panel::'Rate'#95030 = 'Increment'#73::'x+1'"
    )


def test_a_reference_to_a_shared_label_without_its_uid_is_an_error() -> None:
    module = _module(
        [
            _pane("Rate", "input", 1, uid="5020"),
            _pane("Rate", "output", 2, uid="5030"),
        ],
        source=ControlRef("Rate", "5020", "95020"),
    )
    text = render_lvnet(module, display_name="T.vi").replace("#95020", "")
    with pytest.raises(LvnetReconstructError, match="without a #<uid>"):
        reconstruct_module(parse_lvnet(text))


# ---------------------------------------------------------------------------
# A control off the pane: no @k and no requirement word
# ---------------------------------------------------------------------------


def test_a_control_off_the_pane_has_neither_a_slot_nor_a_requirement() -> None:
    module = _module(
        [
            _pane("On", "input", 0, rule=WiringRequirement.OPTIONAL),
            _pane("Off", "output", None, rule=WiringRequirement.UNKNOWN),
        ],
        source=ControlRef("On", None),
    )
    terse, verbose = _views(module)
    _same_but_for_node_slots(terse, verbose)
    assert _front_panel_lines(terse) == ["in 'On'@0 : I32 optional", "out 'Off' : I32"]


def test_an_off_pane_row_with_a_requirement_word_is_a_grammar_error() -> None:
    with pytest.raises(LvnetParseError, match="no requirement word"):
        read_front_panel_line("out 'Off' : I32 required", "line 1")


def test_an_unknown_requirement_on_the_pane_is_a_question_mark() -> None:
    pane = _pane("In", "input", 4, rule=WiringRequirement.UNKNOWN)
    assert front_panel_line_text(pane, None, verbose=True) == "in 'In'@4 : I32 ?"
    assert (
        read_front_panel_line("in 'In'@4 : I32 ?", "x").requirement
        is WiringRequirement.UNKNOWN
    )


# ---------------------------------------------------------------------------
# Settings and the default
# ---------------------------------------------------------------------------


def test_a_caption_is_a_setting_and_a_hidden_one_says_so() -> None:
    module = _module(
        [
            _pane("Go", "input", 0, caption="Go", caption_visible=True),
            _pane("Stop", "input", 1, caption="Stop", caption_visible=False),
        ],
        source=ControlRef("Go", None),
    )
    terse, verbose = _views(module)
    _same_but_for_node_slots(terse, verbose)
    assert _front_panel_lines(terse) == [
        "in 'Go'@0 : I32 with (caption=\"Go\")",
        "in 'Stop'@1 : I32 with (caption=\"Stop\", caption-visible=False)",
    ]


def test_start_state_and_mechanical_action_are_settings() -> None:
    module = _module(
        [
            _pane(
                "Abort",
                "input",
                0,
                starts_hidden=True,
                enable_state=2,
                mechanical_action=4,
            ),
            _pane("Open", "input", 1, enable_state=1, mechanical_action=0),
            _pane("Plain", "input", 2),
        ],
        source=ControlRef("Abort", None),
    )
    terse, verbose = _views(module)
    _same_but_for_node_slots(terse, verbose)
    assert _front_panel_lines(terse) == [
        "in 'Abort'@0 : I32 with (visible=False, disabled=disabled-and-grayed-out, "
        "mechanical-action=latch-when-released)",
        "in 'Open'@1 : I32 with (disabled=disabled)",
        "in 'Plain'@2 : I32",
    ]


def test_every_mechanical_action_and_disabled_state_has_its_own_word() -> None:
    words = [
        front_panel_settings(
            _pane("x", "input", 0, mechanical_action=n), verbose=True
        ).mechanical_action
        for n in range(6)
    ]
    assert [w.value for w in words] == [
        "switch-when-pressed",
        "switch-when-released",
        "switch-until-released",
        "latch-when-pressed",
        "latch-when-released",
        "latch-until-released",
    ]
    states = [
        front_panel_settings(
            _pane("x", "input", 0, enable_state=n), verbose=True
        ).disabled
        for n in range(3)
    ]
    assert states == [
        DisabledState.ENABLED,
        DisabledState.DISABLED,
        DisabledState.DISABLED_AND_GRAYED_OUT,
    ]


def test_the_saved_default_follows_the_settings_in_both_modes() -> None:
    module = _module(
        [
            _pane(
                "Status",
                "input",
                0,
                lv_type=_STRING,
                type_label="String",
                default="Initializing ...",
                enable_state=1,
            ),
            _pane("Empty", "input", 1, lv_type=_STRING, type_label="String"),
        ],
        source=ControlRef("Status", None),
    )
    terse, verbose = _views(module)
    _same_but_for_node_slots(terse, verbose)
    assert _front_panel_lines(terse) == [
        "in 'Status'@0 : String with (disabled=disabled) ; default \"Initializing ...\"",  # noqa: E501
        "in 'Empty'@1 : String",
    ]


def test_a_setting_the_line_does_not_know_is_an_error() -> None:
    with pytest.raises(LvnetParseError, match="unknown setting"):
        read_front_panel_line("in 'x'@0 : I32 with (colour=red)", "line 1")


def test_the_settings_defaults_write_nothing() -> None:
    assert (
        front_panel_settings(_pane("x", "input", 0), verbose=True)
        == FrontPanelSettings()
    )
    assert (
        FrontPanelSettings().mechanical_action is MechanicalAction.SWITCH_WHEN_PRESSED
    )


# ---------------------------------------------------------------------------
# Names that hold the line's own separators
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "label",
    [
        "it's",
        "x = 0?",
        "a : b",
        "a::b",
        "a ; default b",
        'say "hi"',
        "a\\b",
        "2",
        "",
        "Rate (id 7)",
    ],
)
def test_a_label_holding_the_separators_reads_back(label: str) -> None:
    module = _module(
        [_pane(label, "input", 0), _pane("Out", "output", 1)],
        source=ControlRef(label, None),
    )
    terse, _ = _views(module)
    assert control_reference_text(label, None) in terse
    found = read_control_reference(control_reference_text(label, "9"))
    assert found is not None
    assert (found[0].name, found[0].uid) == (label, "9")


def test_a_control_reference_that_is_not_closed_is_a_grammar_error() -> None:
    with pytest.raises(LvnetParseError):
        read_control_reference("front-panel::'open")


def test_a_reference_to_no_control_is_an_error() -> None:
    module = _module([_pane("A", "input", 0)], source=ControlRef("A", None))
    text = render_lvnet(module, display_name="T.vi").replace(
        "= front-panel::'A'", "= front-panel::'Missing'"
    )
    with pytest.raises(LvnetReconstructError, match="names no control"):
        reconstruct_module(parse_lvnet(text))


# ---------------------------------------------------------------------------
# A start state the file does not record is `?`
# ---------------------------------------------------------------------------

_BOOLEAN = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Boolean")


@pytest.mark.parametrize(
    ("fields", "text"),
    [
        ({"starts_hidden": None}, "with (visible=?)"),
        ({"enable_state": None}, "with (disabled=?)"),
        ({"mechanical_action": None}, "with (mechanical-action=?)"),
    ],
)
def test_a_start_state_the_file_does_not_record_is_a_question_mark(
    fields: dict[str, None], text: str
) -> None:
    pane = _pane("Go", "input", 0, lv_type=_BOOLEAN, type_label="Boolean", **fields)
    assert (
        front_panel_line_text(pane, None, verbose=True) == f"in 'Go'@0 : Boolean {text}"
    )
    line = read_front_panel_line(f"in 'Go'@0 : Boolean {text}", "x")
    assert front_panel_settings(pane, verbose=True) == line.settings
    fields = pane_fields(line.settings, None, None)
    assert (
        fields.starts_hidden,
        fields.enable_state,
        fields.mechanical_action,
    ) == (pane.starts_hidden, pane.enable_state, pane.mechanical_action)


def test_every_unrecorded_start_state_round_trips_with_the_rest() -> None:
    module = _module(
        [
            _pane(
                "Go",
                "input",
                0,
                lv_type=_BOOLEAN,
                type_label="Boolean",
                starts_hidden=None,
                enable_state=None,
                mechanical_action=None,
            ),
            _pane("Plain", "input", 1),
        ],
        source=ControlRef("Go", None),
    )
    terse, verbose = _views(module)
    _same_but_for_node_slots(terse, verbose)
    assert _front_panel_lines(terse)[0] == (
        "in 'Go'@0 : Boolean with (visible=?, disabled=?, mechanical-action=?)"
    )


def test_a_question_mark_is_no_value_for_a_caption() -> None:
    with pytest.raises(LvnetParseError):
        read_front_panel_line("in 'x'@0 : I32 with (caption=?)", "x")


def test_a_pane_terminal_with_no_front_panel_object_records_no_start_state() -> None:
    graph_terminal = Terminal(
        id="t1",
        index=0,
        direction=TerminalDirection.INPUT,
        name="x",
        lv_type=_BOOLEAN,
    )
    pane = _pane_terminal(graph_terminal, "input")
    assert (pane.starts_hidden, pane.enable_state, pane.mechanical_action) == (
        None,
        None,
        None,
    )


def test_a_front_panel_control_whose_flags_name_none_records_none() -> None:
    def control(lv_type: LVType, **fields: object) -> FPTerminal:
        return FPTerminal(
            id="c",
            index=0,
            direction=TerminalDirection.INPUT,
            name="x",
            lv_type=lv_type,
            **fields,  # type: ignore[arg-type]
        )

    unread = _pane_terminal(control(_BOOLEAN), TerminalDirection.INPUT)
    assert (unread.starts_hidden, unread.enable_state, unread.mechanical_action) == (
        None,
        None,
        None,
    )
    read = _pane_terminal(
        control(_BOOLEAN, starts_hidden=True, enable_state=2, mechanical_action=4),
        TerminalDirection.INPUT,
    )
    assert (read.starts_hidden, read.enable_state, read.mechanical_action) == (
        True,
        DisabledState.DISABLED_AND_GRAYED_OUT,
        MechanicalAction.LATCH_WHEN_RELEASED,
    )
    # Mechanical Action is a Boolean's property: any other control has none to record.
    assert (
        _pane_terminal(control(_I32), TerminalDirection.INPUT).mechanical_action
        is MechanicalAction.SWITCH_WHEN_PRESSED
    )
