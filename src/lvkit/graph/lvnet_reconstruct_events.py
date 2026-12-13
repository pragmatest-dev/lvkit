"""The events of an Event Structure frame, read back from the frame's header
(``lvnet_event_write`` is the writer): ``<event source> '<event name>'`` with its
settings, one text for each event."""

from __future__ import annotations

import re
from collections.abc import Sequence

from ..models import EventRegRow
from .lvnet_event_name import read_event_type
from .lvnet_event_write import (
    DYNAMIC_WORD,
    LOCK_SETTING,
    PANE_WORD,
    REG_FLAG_LOCK,
    REG_FLAGS_FIELD,
    SETTING_SEPARATOR,
    THIS_APPLICATION_WORD,
    THIS_VI_WORD,
)
from .lvnet_grammar import _LVNET_FRONT_PANEL_WORD
from .lvnet_handles import read_control_reference
from .lvnet_lex import read_name, split_top_level
from .lvnet_quoted import LvnetParseError
from .lvnet_reconstruct_common import (
    HandleTarget,
    LvnetReconstructError,
    control_front_panel_uid,
    control_reference,
)
from .lvnet_settings import split_trailing_group
from .lvnet_unknown import EVENT_SOURCE_KEY, UNKNOWN, scan_unknown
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
from .structure_words import EVENT_WORD, structure_handle

_PANE = re.compile(rf"^{PANE_WORD}#(\d+)")
_ROW_INDEX = re.compile(r"^@(\d+)")
_REG_FLAGS_ITEM = re.compile(rf"^'{REG_FLAGS_FIELD}'=0x([0-9A-Fa-f]{{8}})$")


def _row_source(
    text: str, rows: Sequence[EventRegRow], where: str
) -> tuple[RegisteredEventSource, str]:
    """``(the source, the text after it)`` of the row part that follows
    ``<handle>::dynamic``."""
    name: str | None = None
    if text.startswith("."):
        name, end = read_name(text, 1)
        text = text[end:]
    position = _ROW_INDEX.match(text)
    if position is not None:
        text = text[position.end() :]
        return RegisteredEventSource(name, int(position.group(1)) + 1), text
    if name is None:
        return RegisteredEventSource(None, None), text
    found = [i for i, row in enumerate(rows, start=1) if row.name == name]
    if len(found) != 1:
        raise LvnetReconstructError(
            f"{where}: the registration has {len(found)} rows named {name!r}; "
            f"write '@<position>' after the name"
        )
    return RegisteredEventSource(name, found[0]), text


def _source(
    text: str,
    structure_uid: str,
    rows: Sequence[EventRegRow],
    registry: dict[str, HandleTarget],
    where: str,
) -> tuple[EventSource, str]:
    """``(the source, the text after it)`` of an event."""
    if text.startswith(f"{_LVNET_FRONT_PANEL_WORD}::"):
        found = read_control_reference(text)
        assert found is not None
        end = found[1]
        control = control_reference(text[:end], registry)
        if control is None:
            raise LvnetReconstructError(f"{where}: {text[:end]!r} names no control")
        return (
            FrontPanelEventSource(
                control.name,
                control.terminal_uid,
                control_front_panel_uid(
                    control.name, control.front_panel_uid, registry
                ),
            ),
            text[end:],
        )
    pane = _PANE.match(text)
    if pane is not None:
        return PaneEventSource(pane.group(1)), text[pane.end() :]
    for word, source in (
        (THIS_APPLICATION_WORD, ApplicationEventSource()),
        (THIS_VI_WORD, ThisVIEventSource()),
    ):
        if text.startswith(word):
            return source, text[len(word) :]
    dynamic = f"{structure_handle(EVENT_WORD, structure_uid)}::{DYNAMIC_WORD}"
    if text.startswith(dynamic):
        return _row_source(text[len(dynamic) :], rows, where)
    stored = scan_unknown(text, EVENT_SOURCE_KEY)
    if stored is not None:
        if not stored[0].isascii() or not stored[0].isdigit():
            raise LvnetReconstructError(
                f"{where}: an event source is ?({EVENT_SOURCE_KEY}=<decimal>): {text!r}"
            )
        return UnstoredEventSource(int(stored[0])), text[stored[1] :]
    if text.startswith(UNKNOWN):
        return UnstoredEventSource(None), text[len(UNKNOWN) :]
    raise LvnetReconstructError(f"{where}: not an event source: {text!r}")


def _settings(group: str | None, where: str) -> tuple[bool, int]:
    """``(lock_front_panel, reg_flags_other)`` of an event's settings."""
    lock = True
    word: int | None = None
    for item in split_top_level(group or "", SETTING_SEPARATOR):
        regflags = _REG_FLAGS_ITEM.match(item)
        if item in (f"{LOCK_SETTING}=True", f"{LOCK_SETTING}=False"):
            lock = item.endswith("True")
        elif regflags is not None:
            word = int(regflags.group(1), 16)
        else:
            raise LvnetReconstructError(f"{where}: not an event setting: {item!r}")
    if word is None:
        return lock, 0
    if bool(word & REG_FLAG_LOCK) != lock:
        raise LvnetReconstructError(
            f"{where}: '{REG_FLAGS_FIELD}'=0x{word:08X} and {LOCK_SETTING}="
            f"{lock} disagree about bit 0x1"
        )
    return lock, word & ~REG_FLAG_LOCK


def read_event(
    text: str,
    structure_uid: str,
    rows: Sequence[EventRegRow],
    registry: dict[str, HandleTarget],
) -> NetlistEvent:
    """The event ``text`` states; ``rows`` are the rows of the registration the
    structure's dynamic terminal declares."""
    where = f"event {text!r}"
    group = split_trailing_group(text)
    head, settings = (text, None) if group is None else group
    if head == UNKNOWN:
        lock, other = _settings(settings, where)
        return NetlistEvent(UnstoredEventSource(None), None, lock, other)
    try:
        source, rest = _source(head, structure_uid, rows, registry, where)
        if not rest.startswith(" "):
            raise LvnetReconstructError(
                f"{where}: an event source is followed by a name"
            )
        type_code = read_event_type(rest[1:])
    except LvnetParseError as error:
        raise LvnetReconstructError(f"{where}: {error}") from error
    lock, other = _settings(settings, where)
    return NetlistEvent(source, type_code, lock, other)
