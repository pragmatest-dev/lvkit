"""An Event Structure frame's header as the lvnet text states it (spec §8.2):
``case <event>, <event>:``, each event ``<event source> '<event name>'`` with its
settings, ``front-panel::'Abort' 'Value Change' with (lock-front-panel=False)``.

The source is the control (``front-panel::'<label>'``, with ``#<uid>`` when the label
is shared), ``pane#<uid>``, ``this-application``, ``this-vi``, the row of the
registration the structure's dynamic terminal carries
(``event-structure#12153::dynamic.'Exit'``) or ``?(event-source=<n>)`` for a stored
source lvkit has no word for. A row is named by its name when the registration's rows
have no other one by it, else ``@<k>`` follows (``k``: the row's position, from 0).
``'regFlags'=0x<8 hex digits>`` is the whole stored word, written in verbose text
when a set bit is not decoded.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from ..models import EventRegRow
from ..string_literal import quote_name
from .border_kind import BorderKind
from .event_registration import registration_rows
from .lvnet_event_name import event_type_text
from .lvnet_lex import split_top_level
from .lvnet_settings import settings_group_text
from .lvnet_unknown import EVENT_SOURCE_KEY, UNKNOWN, unknown_text
from .netlist_events import (
    ApplicationEventSource,
    EventSource,
    FrontPanelEventSource,
    NetlistEvent,
    PaneEventSource,
    RegisteredEventSource,
    ThisVIEventSource,
    UnstoredEventSource,
)
from .netlist_models import ScopeTerminal

THIS_APPLICATION_WORD = "this-application"
THIS_VI_WORD = "this-vi"
PANE_WORD = "pane"
DYNAMIC_WORD = "dynamic"
LOCK_SETTING = "lock-front-panel"
REG_FLAGS_FIELD = "regFlags"
REG_FLAG_LOCK = 0x1
SETTING_SEPARATOR = ", "
EVENT_SEPARATOR = ", "

# How a control is named: its label and its terminal's uid.
ControlText = Callable[[str, str | None], str]


def registration_rows_of(terminals: Sequence[ScopeTerminal]) -> list[EventRegRow]:
    """The rows of the registration the structure's dynamic terminal carries."""
    declared = next(
        (
            t.declared.lv_type
            for t in terminals
            if t.net.kind is BorderKind.EVENT_DYNAMIC
        ),
        None,
    )
    return registration_rows(declared)


def row_is_named_uniquely(
    rows: Sequence[EventRegRow], name: str, dyn_index: int
) -> bool:
    """Whether ``name`` alone says which row ``dyn_index`` is: exactly one row has
    it, and it is that one."""
    named = [i for i, row in enumerate(rows, start=1) if row.name == name]
    return named == [dyn_index]


def row_text(source: RegisteredEventSource, rows: Sequence[EventRegRow]) -> str:
    """What follows ``::dynamic``: ``.'<name>'``, ``.'<name>'@<k>`` or ``@<k>``."""
    name, index = source.row, source.dyn_index
    text = f".{quote_name(name)}" if name is not None else ""
    if index is None or (name is not None and row_is_named_uniquely(rows, name, index)):
        return text
    return f"{text}@{index - 1}"


def source_text(
    source: EventSource,
    structure: str,
    rows: Sequence[EventRegRow],
    control_text: ControlText,
) -> str:
    """``source`` as the text spells it; ``structure`` is the Event Structure's
    handle."""
    match source:
        case FrontPanelEventSource():
            return control_text(source.name, source.front_panel_uid)
        case PaneEventSource():
            return f"{PANE_WORD}#{source.uid}"
        case ApplicationEventSource():
            return THIS_APPLICATION_WORD
        case ThisVIEventSource():
            return THIS_VI_WORD
        case RegisteredEventSource():
            return f"{structure}::{DYNAMIC_WORD}{row_text(source, rows)}"
        case UnstoredEventSource():
            if source.code is None:
                return UNKNOWN
            return unknown_text(EVENT_SOURCE_KEY, str(source.code))


def event_settings(event: NetlistEvent, *, verbose: bool) -> list[str]:
    """The items of an event's settings: ``lock-front-panel=False`` when the lock
    option is off, and in verbose text ``'regFlags'=0x…`` with the whole stored word
    when a bit lvkit does not decode is set."""
    items: list[str] = []
    if not event.lock_front_panel:
        items.append(f"{LOCK_SETTING}=False")
    if verbose and event.reg_flags_other:
        word = event.reg_flags_other | (REG_FLAG_LOCK if event.lock_front_panel else 0)
        items.append(f"{quote_name(REG_FLAGS_FIELD)}=0x{word:08X}")
    return items


def event_text(
    event: NetlistEvent,
    structure: str,
    rows: Sequence[EventRegRow],
    control_text: ControlText,
    *,
    verbose: bool,
) -> str:
    """One event: ``<source> <name>[ with (<settings>)]``."""
    source = source_text(event.source, structure, rows, control_text)
    type_text = event_type_text(event.type_code)
    text = (
        UNKNOWN
        if source == UNKNOWN and type_text == UNKNOWN
        else (f"{source} {type_text}")
    )
    items = event_settings(event, verbose=verbose)
    return f"{text}{settings_group_text(items)}"


def split_events(header: str) -> tuple[str, ...]:
    """The text of each event of an event frame's header."""
    return tuple(split_top_level(header, EVENT_SEPARATOR))


def events_header(
    events: Sequence[NetlistEvent],
    structure: str,
    rows: Sequence[EventRegRow],
    control_text: ControlText,
    *,
    verbose: bool,
) -> str:
    """The text between ``case `` and ``:`` of an event frame."""
    return EVENT_SEPARATOR.join(
        event_text(e, structure, rows, control_text, verbose=verbose) for e in events
    )
