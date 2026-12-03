"""Whether a decoded constant holds its type's default value.

A constant's ``structured_value`` is the value the parser decoded from the file:
the text of a scalar, a ``dict`` by field name for a cluster, a ``list`` for an
array. A value equals its type's default when every scalar in it is the zero of
its type, every array in it is empty and every cluster in it has each of its
fields at the default. A value or type this does not read is not the default, so
the value is shown in full.
"""

from __future__ import annotations

from ..lv_type_codes import (
    INTEGER_TYPE_NAMES,
    REAL_FLOAT_TYPE_NAMES,
    is_boolean_type_name,
    is_string_type_name,
)
from ..models import LVType, LVTypeKind, Terminal

# A string leaf is the text's ``repr``; a Path control's default is the absolute
# path with no component.
DEFAULT_PATH_TEXT = 'Path("/")'


def holds_default_value(value: object, lv_type: LVType | None) -> bool:
    """Whether ``value``, decoded for ``lv_type``, is that type's default."""
    if lv_type is None or value is None:
        return False
    if lv_type.kind == LVTypeKind.ARRAY:
        return isinstance(value, list) and not value
    if lv_type.kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF):
        return _cluster_is_default(value, lv_type)
    if lv_type.kind == LVTypeKind.PRIMITIVE:
        return isinstance(value, str) and _scalar_is_default(
            value, lv_type.underlying_type or ""
        )
    return False


def terminal_holds_default(terminal: Terminal) -> bool:
    """Whether a front-panel terminal's saved default is its type's default: its
    decoded value for a cluster or array, its text for any other type."""
    structured = terminal.default_structured
    value = structured if structured is not None else terminal.default_value
    if terminal.lv_type is not None and terminal.lv_type.kind in (
        LVTypeKind.ENUM,
        LVTypeKind.RING,
    ):
        # An enum or ring starts at its first item.
        return str(value) == "0"
    return holds_default_value(value, terminal.lv_type)


def _cluster_is_default(value: object, lv_type: LVType) -> bool:
    fields = lv_type.fields
    if not fields or not isinstance(value, dict) or len(value) != len(fields):
        return False
    # A cluster's fields are its values in order; a control instance can label a
    # field differently from its type.
    return all(
        holds_default_value(item, field.type)
        for item, field in zip(value.values(), fields, strict=True)
    )


def _scalar_is_default(text: str, underlying: str) -> bool:
    if is_boolean_type_name(underlying):
        return text == "False"
    if underlying in INTEGER_TYPE_NAMES:
        return text == "0"
    if underlying in REAL_FLOAT_TYPE_NAMES:
        try:
            return float(text) == 0.0 and not text.startswith("-")
        except ValueError:
            return False
    if is_string_type_name(underlying):
        return text == "''"
    return underlying == "Path" and text == DEFAULT_PATH_TEXT
