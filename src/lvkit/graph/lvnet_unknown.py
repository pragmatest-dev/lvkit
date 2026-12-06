"""The one form of something lvkit does not decode (spec §2.2): ``?`` with what is
known in parentheses, each item named by its fact in LabVIEW's word:
``?(reason="...")``, ``?(class-id=66)``, ``?(event-type=0x80000020)``,
``?(event-source=3)``, ``?(tag-kind=7)``. Bare ``?`` says nothing is known.

One writer (``unknown_text``) and one reader (``scan_unknown``, ``read_unknown``)
for every such item; the facts that have a number or a hex word with a form of
their own (an event's type) are written and read here too.
"""

from __future__ import annotations

import re

from .lvnet_lex import scan_type
from .lvnet_quoted import LvnetParseError

UNKNOWN = "?"
REASON_KEY = "reason"
CLASS_ID_KEY = "class-id"
EVENT_TYPE_KEY = "event-type"
EVENT_SOURCE_KEY = "event-source"
TAG_KIND_KEY = "tag-kind"

_ASSIGN = "="
_EVENT_TYPE_VALUE = re.compile(r"^0x([0-9A-Fa-f]{8})$")
_WORD_MASK = 0xFFFFFFFF


def unknown_text(key: str, value: str) -> str:
    """``?(<key>=<value>)``: what is known of something lvkit does not decode."""
    return f"{UNKNOWN}({key}{_ASSIGN}{value})"


def scan_unknown(text: str, key: str) -> tuple[str, int] | None:
    """``(value text, end)`` of the ``?(<key>=<value>)`` that ``text`` starts with,
    where ``end`` is the index after its ``)``; ``None`` when ``text`` does not
    start with that item."""
    prefix = f"{UNKNOWN}({key}{_ASSIGN}"
    if not text.startswith(prefix):
        return None
    end = scan_type(text, 0)
    return text[len(prefix) : end - 1], end


def read_unknown(text: str, key: str) -> str | None:
    """The value text of ``text`` when it is exactly ``?(<key>=<value>)``, else
    ``None``."""
    found = scan_unknown(text, key)
    if found is None or found[1] != len(text):
        return None
    return found[0]


def read_number(text: str, key: str) -> int | None:
    """The number of the exact item ``?(<key>=<decimal>)``; ``None`` when ``text``
    is not that item."""
    value = read_unknown(text, key)
    if value is None:
        return None
    if not value.isascii() or not value.isdigit():
        raise LvnetParseError(f"{key} is a decimal number: {text!r}")
    return int(value)


def unknown_event_type_text(code: int) -> str:
    """``?(event-type=0x<8 hex digits>)``: an event type lvkit has no name for."""
    return unknown_text(EVENT_TYPE_KEY, f"0x{code & _WORD_MASK:08X}")


def read_unknown_event_type(text: str) -> int | None:
    """The stored word of the exact item ``?(event-type=0x<8 hex digits>)``, as
    unsigned; ``None`` when ``text`` is not that item."""
    value = read_unknown(text, EVENT_TYPE_KEY)
    if value is None:
        return None
    found = _EVENT_TYPE_VALUE.match(value)
    if found is None:
        raise LvnetParseError(f"an event type is 0x<8 hex digits>: {text!r}")
    return int(found.group(1), 16)
