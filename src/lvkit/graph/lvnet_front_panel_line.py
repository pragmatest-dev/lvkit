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
from ..string_literal import quote_name
from .interface_order import WiringRequirement
from .lvnet_grammar import (
    _LVNET_ANNOTATION_SEP,
    _LVNET_DEFAULT_KEYWORD,
    _LVNET_TYPE_SEP,
    _LVNET_UNWIRED,
)
from .lvnet_lex import find_top_level, read_name, scan_uid, split_type_prefix
from .lvnet_quoted import LvnetParseError
from .lvnet_settings import lvnet_settings_group, read_trailing_settings
from .lvnet_type_write import UNKNOWN, type_text
from .lvnet_value_write import scalar_text, value_text
from .netlist_models import (
    ConnectorPaneTerminal,
    DisabledState,
    FrontPanelSettings,
    MechanicalAction,
    NameText,
    TypeText,
    UidText,
)
from .netlist_value import pane_holds_type_default

_NAME_QUOTE = "'"
_UID_MARK = "#"
_INDEX_MARK = "@"
_DIRECTIONS = {"in": "input", "out": "output"}
_DEFAULT_CLAUSE = f"{_LVNET_ANNOTATION_SEP}{_LVNET_DEFAULT_KEYWORD} "

_REQUIREMENT_WORDS = {
    WiringRequirement.REQUIRED: "required",
    WiringRequirement.OPTIONAL: "optional",
    WiringRequirement.UNKNOWN: _LVNET_UNWIRED,
}
_REQUIREMENT_BY_WORD = {word: req for req, word in _REQUIREMENT_WORDS.items()}

# NI's value n of the Disabled property and of Mechanical Action is the n-th item.
_DISABLED_BY_VALUE = {
    ENABLE_STATE_ENABLED: DisabledState.ENABLED,
    ENABLE_STATE_DISABLED: DisabledState.DISABLED,
    ENABLE_STATE_GREYED_OUT: DisabledState.DISABLED_AND_GRAYED_OUT,
}
_VALUE_BY_DISABLED = {state: value for value, state in _DISABLED_BY_VALUE.items()}
_MECHANICAL_ACTIONS = tuple(MechanicalAction)
assert [m.value for m in _MECHANICAL_ACTIONS] == [
    name.lower().replace(" ", "-") for name in MECHANICAL_ACTION_NAMES
]


def _written_class(class_name: str | None, *, verbose: bool) -> TypeText | None:
    """A VI Server class as its setting writes it: verbose writes every class,
    terse only one that is not the usual class of its type (§3)."""
    if class_name is None or (not verbose and is_usual_class(class_name)):
        return None
    return TypeText(class_name)


def _uid(uid: str | None, *, verbose: bool) -> UidText | None:
    return UidText(uid) if verbose and uid is not None else None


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
        stored_class=(
            NameText(pane.stored_class)
            if verbose and pane.stored_class is not None
            else None
        ),
        element_stored_class=(
            NameText(pane.element_stored_class)
            if verbose and pane.element_stored_class is not None
            else None
        ),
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
        disabled=(
            None if pane.enable_state is None else _DISABLED_BY_VALUE[pane.enable_state]
        ),
        mechanical_action=(
            None
            if pane.mechanical_action is None
            else _MECHANICAL_ACTIONS[pane.mechanical_action]
        ),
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


def front_panel_token(name: str, uid: str | None, index: int | None) -> str:
    """``'<label>'``, with ``#<uid>`` and ``@<k>`` after it when given."""
    text = quote_name(name)
    if uid is not None:
        text += f"{_UID_MARK}{uid}"
    if index is not None:
        text += f"{_INDEX_MARK}{index}"
    return text


def interface_line_text(pane: ConnectorPaneTerminal, uid: str | None = None) -> str:
    """``in|out '<label>'[#<uid>][@<k>] : <type> [<requirement>]``: a connector-pane
    terminal's line without its settings or default, which is all a ``uses:``
    entry's connector-pane line holds (§7a)."""
    direction = "in" if pane.direction == "input" else "out"
    text = (
        f"{direction} {front_panel_token(pane.name, uid, pane.index)}"
        f"{_LVNET_TYPE_SEP}{type_text(pane.lv_type)}"
    )
    requirement = (
        _REQUIREMENT_WORDS.get(pane.wiring_requirement)
        if pane.index is not None
        else None
    )
    if requirement is not None:
        text += f" {requirement}"
    return text


def front_panel_line_text(
    pane: ConnectorPaneTerminal, uid: str | None, *, verbose: bool
) -> str:
    """One front-panel terminal's line; ``uid`` is written when the label is
    shared."""
    text = interface_line_text(pane, uid)
    text += lvnet_settings_group(front_panel_settings(pane, verbose=verbose))
    default = pane_default_clause(pane)
    if default is not None:
        text += f"{_DEFAULT_CLAUSE}{default}"
    return text


def dependency_line_text(pane: ConnectorPaneTerminal) -> str:
    """A ``uses:`` entry's connector-pane line (§7a): what a caller sees of the
    callee's pane, which is the terminal's name, slot, type, requirement and
    default; the control's own settings and uids belong to the callee's file."""
    text = interface_line_text(pane)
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


def _read_token(text: str) -> tuple[str, str | None, int | None, int]:
    """``(label, uid, index, the index after it)`` of the token at the start of
    ``text``."""
    if text[:1] != _NAME_QUOTE:
        raise LvnetParseError(f"expected a quoted label at {text!r}")
    name, i = read_name(text)
    uid: str | None = None
    if text[i : i + 1] == _UID_MARK:
        end = scan_uid(text, i)
        if end is None:
            raise LvnetParseError(f"a label's #<uid> is digits: {text!r}")
        uid = text[i + 1 : end]
        i = end
    index: int | None = None
    if text[i : i + 1] == _INDEX_MARK:
        j = i + 1
        while j < len(text) and text[j].isdigit():
            j += 1
        if j == i + 1:
            raise LvnetParseError(f"'@' with no index in a terminal: {text!r}")
        index = int(text[i + 1 : j])
        i = j
    return name, uid, index, i


def read_front_panel_line(content: str, where: str) -> FrontPanelLine:
    """The line ``content`` (indent already removed) says; a line that is not one
    is a grammar violation naming ``where``."""
    word, _, rest = content.partition(" ")
    direction = _DIRECTIONS.get(word)
    if direction is None:
        raise LvnetParseError(
            f"{where}: expected an 'in '/'out' front-panel terminal line, "
            f"got {content!r}"
        )
    try:
        name, uid, index, end = _read_token(rest)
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
    if len(words) > 1 or (words and words[0] not in _REQUIREMENT_BY_WORD):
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
        requirement = _REQUIREMENT_BY_WORD[words[0]]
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
    enable_state: int | None
    mechanical_action: int | None
    control_class: str | None
    stored_class: str | None
    element_control_class: str | None
    element_stored_class: str | None
    front_panel_uid: str | None
    terminal_uid: str | None


def _plain(value: str | None) -> str | None:
    """A setting's text as the plain ``str`` the model holds."""
    return None if value is None else str(value)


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
        enable_state=(
            None if settings.disabled is None else _VALUE_BY_DISABLED[settings.disabled]
        ),
        mechanical_action=(
            None
            if settings.mechanical_action is None
            else _MECHANICAL_ACTIONS.index(settings.mechanical_action)
        ),
        control_class=_plain(settings.class_),
        stored_class=_plain(settings.stored_class),
        element_control_class=_plain(settings.element_class),
        element_stored_class=_plain(settings.element_stored_class),
        front_panel_uid=front_panel_uid,
        terminal_uid=terminal_uid,
    )
