"""The ``Picture(...)`` value of lvnet (spec §10.3): ``Picture()`` for an empty
picture; ``Picture(Operation(code=<n>, PictureBytes("<base64>")), ...)`` for one
that holds drawing, one ``Operation`` per stored record in stored order, ``code`` the
record's operation number and the bytes its payload exactly.
"""

from __future__ import annotations

import base64
import binascii

from ..picture_records import PictureData, PictureRecord
from .lvnet_lex import keyword_part, split_top_level
from .lvnet_quoted import (
    LvnetParseError,
    scan_quoted_literal,
    unescape_lvnet_string,
)
from .type_default_value import EMPTY_PICTURE_TEXT

PICTURE_WORD = "Picture"
OPERATION_WORD = "Operation"
PICTURE_BYTES_WORD = "PictureBytes"
CODE_KEY = "code"
_ITEM_QUOTES = "'\""


def picture_text(picture: PictureData) -> str:
    """``Picture()`` or ``Picture(Operation(code=<n>, PictureBytes("...")), ...)``."""
    operations = [
        f"{OPERATION_WORD}({CODE_KEY}={record.opcode}, "
        f'{PICTURE_BYTES_WORD}("{base64.b64encode(record.payload).decode("ascii")}"))'
        for record in picture.records
    ]
    return f"{PICTURE_WORD}({', '.join(operations)})"


def read_picture(token: str) -> PictureData | str:
    """The picture ``token`` writes: the empty picture's text for ``Picture()``,
    else its records."""
    items = _items(token, PICTURE_WORD)
    if not items:
        return EMPTY_PICTURE_TEXT
    return PictureData(tuple(_read_operation(item) for item in items))


def _items(token: str, head: str) -> list[str]:
    if not (token.startswith(f"{head}(") and token.endswith(")")):
        raise LvnetParseError(f"expected {head}(...), found {token!r}")
    return split_top_level(token[len(head) + 1 : -1], ",", quotes=_ITEM_QUOTES)


def _read_operation(item: str) -> PictureRecord:
    parts = _items(item, OPERATION_WORD)
    if len(parts) != 2:
        raise LvnetParseError(f"an Operation has a code and bytes: {item!r}")
    named = keyword_part(parts[0])
    if named is None or named[0] != CODE_KEY or not named[1].isdigit():
        raise LvnetParseError(f"an Operation starts with code=<number>: {item!r}")
    (payload,) = _items(parts[1], PICTURE_BYTES_WORD)
    if not payload.startswith('"') or scan_quoted_literal(payload, 0) != len(payload):
        raise LvnetParseError(f"PictureBytes holds one quoted string: {item!r}")
    try:
        data = base64.b64decode(unescape_lvnet_string(payload), validate=True)
    except binascii.Error:
        raise LvnetParseError(f"PictureBytes is not base64: {item!r}") from None
    return PictureRecord(int(named[1]), data)
