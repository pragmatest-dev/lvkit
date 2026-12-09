"""A front-panel terminal's line (spec §3, §5): ``in|out '<label>'[#<uid>][@<k>] :
<type> [<requirement>] [with (<settings>)] [; default <value>]``.

``@<k>`` is the connector-pane slot and is written exactly when the control is on
the pane; ``#<uid>`` is the control's front-panel uid, written in verbose text on
every line and in terse text only when another control or indicator has the label
(verbose text also writes the control's block-diagram terminal as the setting
``terminal=#<uid>``). ``<requirement>`` is ``required``, ``optional`` or ``?``
(recommended, LabVIEW's default, is not written), and only on a control on the
connector pane. The settings are
``FrontPanelSettings``. The writer and the reader are here side by side so the words
each maps are written once.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..control_classes import is_usual_class
from ..models import LVType, ScalarValue, StructuredValue, keeps_default_bytes
from ..parser.flags import (
    ENABLE_STATE_DISABLED,
    ENABLE_STATE_ENABLED,
    ENABLE_STATE_GREYED_OUT,
    MECHANICAL_ACTION_NAMES,
)
from .interface_order import WiringRequirement
from .lvnet_grammar import (
    _LVNET_ANNOTATION_SEP,
    _LVNET_DEFAULT_KEYWORD,
    _LVNET_TYPE_SEP,
)
from .lvnet_lex import find_top_level, split_type_prefix
from .lvnet_pane_item import (
    DIRECTIONS,
    REQUIREMENT_BY_WORD,
    REQUIREMENT_WORDS,
    front_panel_token,
    item_text,
    read_token,
)
from .lvnet_quoted import LvnetParseError
from .lvnet_settings import lvnet_settings_group, read_trailing_settings
from .lvnet_type_write import UNKNOWN, Expansion, type_text
from .lvnet_value_write import scalar_text, value_text
from .netlist_models import (
    ConnectorPaneTerminal,
    DisabledState,
    FrontPanelSettings,
    MechanicalAction,
)
from .netlist_value import pane_holds_type_default

_DEFAULT_CLAUSE = f"{_LVNET_ANNOTATION_SEP}{_LVNET_DEFAULT_KEYWORD} "

# NI's value n of the Disabled property and of Mechanical Action is the n-th item.
_DISABLED_BY_VALUE = {
    ENABLE_STATE_ENABLED: DisabledState.ENABLED,
    ENABLE_STATE_DISABLED: DisabledState.DISABLED,
    ENABLE_STATE_GREYED_OUT: DisabledState.DISABLED_AND_GRAYED_OUT,
}
_VALUE_BY_DISABLED = {state: value for value, state in _DISABLED_BY_VALUE.items()}
_MECHANICAL_ACTIONS = tuple(MechanicalAction)


def disabled_state_of(stored: int | None) -> DisabledState | None:
    """The Disabled value the file's number ``stored`` is (``None`` for none)."""
    return None if stored is None else _DISABLED_BY_VALUE[stored]


def stored_disabled_state(state: DisabledState | None) -> int | None:
    """The number the file stores for the Disabled value ``state``."""
    return None if state is None else _VALUE_BY_DISABLED[state]


def mechanical_action_of(stored: int | None) -> MechanicalAction | None:
    """The Mechanical Action the file's number ``stored`` is (``None`` for none)."""
    return None if stored is None else _MECHANICAL_ACTIONS[stored]


def stored_mechanical_action(action: MechanicalAction | None) -> int | None:
    """The number the file stores for the Mechanical Action ``action``."""
    return None if action is None else _MECHANICAL_ACTIONS.index(action)
assert [m.value for m in _MECHANICAL_ACTIONS] == [
    name.lower().replace(" ", "-") for name in MECHANICAL_ACTION_NAMES
]


def _written_class(class_name: str | None, *, verbose: bool) -> str | None:
    """A VI Server class as its setting writes it: verbose writes every class,
    terse only one that is not the usual class of its type (§3)."""
    if class_name is None or (not verbose and is_usual_class(class_name)):
        return None
    return class_name


def _uid(uid: str | None, *, verbose: bool) -> str | None:
    return uid if verbose else None


def front_panel_settings(
    pane: ConnectorPaneTerminal, *, verbose: bool
) -> FrontPanelSettings:
    """The settings a pane terminal's line writes in one mode: verbose adds the
    stored classes and the terminal uid and writes every class; terse writes a class
    only when it is not the usual class of its type (§3)."""
    caption = pane.caption
    return FrontPanelSettings(
        class_=_written_class(pane.control_class, verbose=verbose),
        element_class=_written_class(pane.element_control_class, verbose=verbose),
        stored_class=pane.stored_class if verbose else None,
        element_stored_class=pane.element_stored_class if verbose else None,
        caption=caption,
        caption_visible=pane.caption_visible if caption is not None else True,
        unit_label=(
            pane.unit_label if verbose or pane.unit_label_visible else None
        ),
        unit_label_visible=(
            pane.unit_label_visible
            if verbose and pane.unit_label is not None
            else True
        ),
        visible=None if pane.starts_hidden is None else not pane.starts_hidden,
        disabled=pane.enable_state,
        mechanical_action=pane.mechanical_action,
        terminal=_uid(pane.terminal_uid, verbose=verbose),
    )


def default_clause(
    default: ScalarValue | StructuredValue, lv_type: LVType | None
) -> str | None:
    """The value of a ``default`` clause for a control of ``lv_type`` that saves
    ``default``: the saved value, ``?`` when the file records none, nothing when it
    is the type's own default."""
    if default is None:
        return UNKNOWN
    if pane_holds_type_default(default, lv_type):
        return None
    if keeps_default_bytes(lv_type):
        return value_text(default, lv_type)
    return scalar_text(default, lv_type)  # type: ignore[arg-type]


def pane_default_clause(pane: ConnectorPaneTerminal) -> str | None:
    """The value of a pane terminal's ``; default`` clause (``default_clause``)."""
    return default_clause(pane.default, pane.lv_type)


def interface_line_text(
    pane: ConnectorPaneTerminal,
    uid: str | None = None,
    expansion: Expansion | None = None,
) -> str:
    """``in|out '<label>'[#<uid>][@<k>] : <type> [<requirement>]``: a connector-pane
    terminal's line without its settings or default, which is all a ``uses:``
    entry's connector-pane line holds (§7a). ``expansion`` says which named types
    are written by their structure."""
    requirement = (
        REQUIREMENT_WORDS.get(pane.wiring_requirement)
        if pane.index is not None
        else None
    )
    return item_text(
        pane.direction,
        front_panel_token(pane.name, uid, pane.index),
        type_text(pane.lv_type, expansion),
        requirement,
    )


def front_panel_line_text(
    pane: ConnectorPaneTerminal,
    uid: str | None,
    expansion: Expansion | None = None,
    *,
    verbose: bool,
) -> str:
    """One front-panel terminal's line; ``uid`` is written when the label is
    shared."""
    text = interface_line_text(pane, uid, expansion)
    text += lvnet_settings_group(front_panel_settings(pane, verbose=verbose))
    default = pane_default_clause(pane)
    if default is not None:
        text += f"{_DEFAULT_CLAUSE}{default}"
    return text


def dependency_line_text(
    pane: ConnectorPaneTerminal, expansion: Expansion | None = None
) -> str:
    """A ``uses:`` entry's connector-pane line (§7a): what a caller sees of the
    callee's pane, which is the terminal's name, slot, type, requirement and
    default; the control's own settings and uids belong to the callee's file.
    ``expansion`` says which named types are written by their structure."""
    text = interface_line_text(pane, None, expansion)
    default = pane_default_clause(pane)
    if default is not None:
        text += f"{_DEFAULT_CLAUSE}{default}"
    return text


@dataclass(frozen=True)
class FrontPanelLine:
    """What one front-panel terminal line says. ``requirement`` is the line's
    ``WiringRequirement`` (unknown for a control off the pane) and ``default`` the
    text after ``; default``, or ``None`` when the line has none."""

    direction: str  # "input" | "output"
    name: str
    uid: str | None
    index: int | None
    type: str
    requirement: WiringRequirement
    settings: FrontPanelSettings
    default: str | None


def read_front_panel_line(content: str, where: str) -> FrontPanelLine:
    """The line ``content`` (indent already removed) says; a line that is not one
    is a grammar violation naming ``where``."""
    word, _, rest = content.partition(" ")
    direction = DIRECTIONS.get(word)
    if direction is None:
        raise LvnetParseError(
            f"{where}: expected an 'in '/'out' front-panel terminal line, "
            f"got {content!r}"
        )
    try:
        name, uid, index, end = read_token(rest)
        assert name is not None
        if not rest[end:].startswith(_LVNET_TYPE_SEP):
            raise LvnetParseError(f"missing ' : <Type>' clause (§3): {content!r}")
        type_str, tail = split_type_prefix(rest[end + len(_LVNET_TYPE_SEP) :])
    except LvnetParseError as error:
        raise LvnetParseError(f"{where}: {error}") from error
    default: str | None = None
    at = find_top_level(tail, _DEFAULT_CLAUSE)
    if at != -1:
        default = tail[at + len(_DEFAULT_CLAUSE) :]
        tail = tail[:at]
    head, settings = read_trailing_settings(FrontPanelSettings, tail, where)
    words = head.split()
    if len(words) > 1 or (words and words[0] not in REQUIREMENT_BY_WORD):
        raise LvnetParseError(
            f"{where}: unexpected text after the type: {head.strip()!r}"
        )
    if index is None and words:
        raise LvnetParseError(
            f"{where}: a control that is not on the connector pane has no "
            f"requirement word: {content!r}"
        )
    if index is None:
        requirement = WiringRequirement.UNKNOWN
    elif words:
        requirement = REQUIREMENT_BY_WORD[words[0]]
    else:
        requirement = WiringRequirement.RECOMMENDED
    return FrontPanelLine(
        direction=direction,
        name=name,
        uid=uid,
        index=index,
        type=type_str,
        requirement=requirement,
        settings=settings if settings is not None else FrontPanelSettings(),
        default=default,
    )


def read_interface_line(content: str, where: str) -> FrontPanelLine:
    """The ``uses:`` entry connector-pane line ``content`` says: a front-panel
    terminal line with no ``#<uid>`` and no settings (§7a)."""
    line = read_front_panel_line(content, where)
    if line.uid is not None or line.settings != FrontPanelSettings():
        raise LvnetParseError(
            f"{where}: a 'uses:' connector-pane line has no uid and no "
            f"settings: {content!r}"
        )
    return line


@dataclass(frozen=True)
class PaneFields:
    """The ``ConnectorPaneTerminal`` fields a line's settings give."""

    caption: str | None
    caption_visible: bool
    unit_label: str | None
    unit_label_visible: bool
    starts_hidden: bool | None
    enable_state: DisabledState | None
    mechanical_action: MechanicalAction | None
    control_class: str | None
    stored_class: str | None
    element_control_class: str | None
    element_stored_class: str | None
    front_panel_uid: str | None
    terminal_uid: str | None


def pane_fields(
    settings: FrontPanelSettings,
    front_panel_uid: str | None,
    terminal_uid: str | None,
) -> PaneFields:
    """The fields of a ``ConnectorPaneTerminal`` a line's settings say, in the form
    the model holds them; ``front_panel_uid`` is the line's ``#<uid>`` and
    ``terminal_uid`` the block diagram uid it identifies the control by."""
    return PaneFields(
        caption=settings.caption,
        caption_visible=(
            settings.caption_visible if settings.caption is not None else False
        ),
        unit_label=settings.unit_label,
        unit_label_visible=(
            settings.unit_label is not None and settings.unit_label_visible
        ),
        starts_hidden=None if settings.visible is None else not settings.visible,
        enable_state=settings.disabled,
        mechanical_action=settings.mechanical_action,
        control_class=settings.class_,
        stored_class=settings.stored_class,
        element_control_class=settings.element_class,
        element_stored_class=settings.element_stored_class,
        front_panel_uid=front_panel_uid,
        terminal_uid=terminal_uid,
    )
