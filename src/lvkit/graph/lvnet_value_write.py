"""The lvnet text of a value, written from its type (spec §10.3).

A scalar kind is written here: a number (``lvnet_number``), a Boolean, a string, an
enum or ring (``<n> '<item>'``, the bare number when it is no item), a Path
(``Path("/C/Users")``, ``NotAPath``) and Not a Refnum (``NotARefnum``). The type
decides the form, never the text.
"""

from __future__ import annotations

from ..lv_type_codes import INTEGER_TYPE_NAMES, REAL_FLOAT_TYPE_NAMES
from ..models import LVType, LVTypeKind, ScalarValue
from ..parser.refnum_value import NULL_REFNUM, holds_handle
from ..path_value import is_path_text
from ..string_literal import quote_name
from .lvnet_number import number_text
from .lvnet_scalar import (
    DisplayText,
    escape_control_chars,
    is_display_text_type,
    lvnet_literal_token,
    lvnet_typed_scalar,
)

NOT_A_REFNUM = "NotARefnum"


def value_text(value: ScalarValue, lv_type: LVType | None) -> str:
    """The lvnet text of ``value`` of ``lv_type``. A value of a type that is written
    as display text (an array, a cluster: ``is_display_text_type``) is that text as
    the graph holds it; every other value is ``scalar_text``."""
    if isinstance(value, DisplayText) or (
        isinstance(value, str) and is_display_text_type(lv_type)
    ):
        return escape_control_chars(value)
    return scalar_text(value, lv_type)


def scalar_text(value: ScalarValue, lv_type: LVType | None) -> str:
    """The lvnet text of a scalar ``value`` of ``lv_type``: a number, a Boolean, a
    string, an enum or ring, a Path, Not a Refnum. ``value`` is the parser's leaf
    text or the typed Python value; a string is the text it holds. A value the type
    does not read is written as the literal it is (a quoted string)."""
    if lv_type is not None:
        text = _typed_text(value, lv_type)
        if text is not None:
            return text
    return lvnet_literal_token(lvnet_typed_scalar(value, lv_type))


def enum_item_suffix(value: ScalarValue, lv_type: LVType | None) -> str:
    """`` '<item>'`` after the number of an enum or ring value that names an item,
    else ``""``."""
    item = lv_type.item_for(value) if lv_type is not None else None
    return "" if item is None else f" {quote_name(item)}"


def _typed_text(value: ScalarValue, lv_type: LVType) -> str | None:
    """``value`` written by its type, or None when the type reads no such value."""
    if holds_handle(lv_type) and value == NULL_REFNUM:
        return NOT_A_REFNUM
    underlying = lv_type.underlying_type or ""
    if underlying == "Path":
        return value if isinstance(value, str) and is_path_text(value) else None
    ordinal = ordinal_text(value, lv_type)
    if ordinal is not None:
        return ordinal
    if lv_type.kind != LVTypeKind.PRIMITIVE:
        return None
    if underlying in INTEGER_TYPE_NAMES:
        return _integer_text(value)
    if underlying in REAL_FLOAT_TYPE_NAMES:
        return _float_text(value, underlying)
    return None


def ordinal_text(value: ScalarValue, lv_type: LVType) -> str | None:
    """``<n> '<item>'`` for the value of an enum or ring (a type that has items),
    the bare number when it is no item; None for any other type or a value that is
    no whole number."""
    if lv_type.kind not in (LVTypeKind.ENUM, LVTypeKind.RING) and not lv_type.values:
        return None
    integer = _integer_text(value)
    if integer is None:
        return None
    return integer + enum_item_suffix(value, lv_type)


def _integer_text(value: ScalarValue) -> str | None:
    if isinstance(value, (bool, float)) or not isinstance(value, (int, str)):
        return None
    try:
        return str(int(value))
    except ValueError:
        return None


def _float_text(value: ScalarValue, underlying: str) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    leaf = repr(value) if isinstance(value, float) else str(value)
    try:
        float(leaf)
    except ValueError:
        return None
    return number_text(leaf, underlying)
