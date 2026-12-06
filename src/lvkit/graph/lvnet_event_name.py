"""An event's type as the lvnet text states it (spec §8.2): the event's name
(``'Value Change'``, ``'Timeout'``, ``'User Event'``), or
``?(event-type=0x<8 hex digits>)`` for a stored code lvkit has no name for, or ``?``
when the file stores none.

The names are the ones that name an event in a frame's label
(``parser.nodes.event.CONFIRMED_EVENT_TYPES``) and the User Event.
"""

from __future__ import annotations

from ..parser.nodes.event import CONFIRMED_EVENT_TYPES
from ..string_literal import quote_name
from .lvnet_lex import read_name
from .lvnet_quoted import LvnetParseError
from .lvnet_type_write import USER_EVENT_CODE, USER_EVENT_NAME
from .lvnet_unknown import UNKNOWN, read_unknown_event_type, unknown_event_type_text

_EVENT_NAMES: dict[int, str] = {
    **CONFIRMED_EVENT_TYPES,
    USER_EVENT_CODE: USER_EVENT_NAME,
}
_CODE_BY_NAME = {name: code for code, name in _EVENT_NAMES.items()}
_WORD_BITS = 32


def event_type_text(code: int | None) -> str:
    """The event type ``code`` (as the file stores it, signed) as its name, its
    code in hex, or ``?``."""
    if code is None:
        return UNKNOWN
    name = _EVENT_NAMES.get(code)
    if name is not None:
        return quote_name(name)
    return unknown_event_type_text(code)


def read_event_type(text: str) -> int | None:
    """The stored event type ``text`` states; ``None`` for ``?``."""
    if text == UNKNOWN:
        return None
    if text.startswith("'"):
        name, end = read_name(text)
        code = _CODE_BY_NAME.get(name)
        if end != len(text) or code is None:
            raise LvnetParseError(f"not an event name lvkit knows: {text!r}")
        return code
    code = read_unknown_event_type(text)
    if code is None:
        raise LvnetParseError(f"not an event type: {text!r}")
    return code - (1 << _WORD_BITS) if code >= 1 << (_WORD_BITS - 1) else code
