"""The value an lvnet value text writes: the inverse of ``lvnet_value_write``.

A scalar kind is read here: a number, a Boolean, a string, an enum or ring
(``<n> '<item>'``, the bare number), a Path and Not a Refnum. A token is told by its
form (spec §2.2); the type gives a number its Python type.
"""

from __future__ import annotations

from ..lv_type_codes import INTEGER_TYPE_NAMES, REAL_FLOAT_TYPE_NAMES
from ..models import LVType, LVTypeKind, ScalarValue
from ..parser.refnum_value import NULL_REFNUM, holds_handle
from ..path_value import is_path_text
from .lvnet_lex import read_name
from .lvnet_number import read_number
from .lvnet_quoted import LvnetParseError, scan_quoted_literal, unescape_lvnet_string
from .lvnet_value_write import NOT_A_REFNUM

_NUMBER_WORDS = ("Inf", "-Inf", "NaN")
_NEGATIVE = "-"


def is_scalar_value_text(text: str) -> bool:
    """Whether ``text`` reads as a scalar value in a value position: a quoted string,
    a Boolean, a number (with its enum or ring item), a Path or Not a Refnum."""
    try:
        read_scalar(text, None)
    except ValueError:
        return False
    return True


def read_scalar(text: str, lv_type: LVType | None) -> ScalarValue:
    """The value ``text`` writes, of ``lv_type`` (None when the type is not known).
    Raises ``ValueError`` for text that is none of the scalar forms or no value of
    the type."""
    token = text.strip()
    if token == NOT_A_REFNUM:
        if lv_type is not None and not holds_handle(lv_type):
            raise LvnetParseError(f"{token} is not a value of {lv_type}")
        return NULL_REFNUM
    if is_path_text(token):
        return token
    if token.startswith('"'):
        if scan_quoted_literal(token, 0) != len(token):
            raise LvnetParseError(f"trailing text after quoted literal: {token!r}")
        return unescape_lvnet_string(token)
    if token == "True":
        return True
    if token == "False":
        return False
    number, _, item = token.partition(" ")
    if not _is_number_token(number):
        raise LvnetParseError(f"cannot read {token!r} as a value")
    if item:
        _check_item(item)
    return _number_value(number, lv_type)


def _is_number_token(token: str) -> bool:
    """A number is a digit or ``-`` then a digit, or a word of ``_NUMBER_WORDS``."""
    if token in _NUMBER_WORDS:
        return True
    digits = token[1:] if token.startswith(_NEGATIVE) else token
    return digits[:1].isascii() and digits[:1].isdigit()


def _check_item(text: str) -> None:
    """``text`` is exactly one item name, ``'<item>'``."""
    name = text.lstrip()
    _, end = read_name(name)
    if end != len(name):
        raise LvnetParseError(f"text after the item name: {text!r}")


def _number_value(token: str, lv_type: LVType | None) -> ScalarValue:
    """``token`` as the Python number its type holds: an int for an integer, enum or
    ring, a float for a real; with no type, an int when it is one, else a float."""
    underlying = (lv_type.underlying_type or "") if lv_type is not None else ""
    if lv_type is not None and (
        lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING)
        or lv_type.values
        or underlying in INTEGER_TYPE_NAMES
    ):
        return int(token)
    if underlying in REAL_FLOAT_TYPE_NAMES:
        return float(read_number(token, underlying))
    try:
        return int(token)
    except ValueError:
        return float(read_number(token, "NumFloat64"))
