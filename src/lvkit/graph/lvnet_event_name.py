"""An event's type as the lvnet text states it (spec §8.2): the event's name
(``'Value Change'``, ``'Timeout'``, ``'User Event'``), or ``?0x<8 hex digits>`` for
a stored code lvkit has no name for, or ``?`` when the file stores none.

The names are the ones that name an event in a frame's label
(``parser.nodes.event.CONFIRMED_EVENT_TYPES``) and the User Event.
"""

from __future__ import annotations

import re

from ..parser.nodes.event import CONFIRMED_EVENT_TYPES
from ..string_literal import quote_name
from .lvnet_lex import read_name
from .lvnet_quoted import LvnetParseError
from .lvnet_type_write import UNKNOWN, USER_EVENT_CODE, USER_EVENT_NAME

_EVENT_NAMES: dict[int, str] = {
    **CONFIRMED_EVENT_TYPES,
    USER_EVENT_CODE: USER_EVENT_NAME,
}
_CODE_BY_NAME = {name: code for code, name in _EVENT_NAMES.items()}
_HEX_CODE = re.compile(r"^\?0x([0-9A-Fa-f]{8})$")
_WORD_BITS = 32


def event_type_text(code: int | None) -> str:
    """The event type ``code`` (as the file stores it, signed) as its name, its
    code in hex, or ``?``."""
    if code is None:
        return UNKNOWN
    name = _EVENT_NAMES.get(code)
    if name is not None:
        return quote_name(name)
    return f"{UNKNOWN}0x{code & 0xFFFFFFFF:08X}"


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
    found = _HEX_CODE.match(text)
    if found is None:
        raise LvnetParseError(f"not an event type: {text!r}")
    code = int(found.group(1), 16)
    return code - (1 << _WORD_BITS) if code >= 1 << (_WORD_BITS - 1) else code
