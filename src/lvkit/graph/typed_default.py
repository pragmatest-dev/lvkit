"""A catalog default read against the type of the input it is for.

A catalog terminal records its default as a scalar or a JSON list
(``terminal_default``); the call records the input's type. ``typed_default`` reads
the default as a value of that type and gives both forms a decoded constant of the
type has (the parser's ``_decode_element``): the text a view shows
(``TypedDefault.display``) and the decoded value the code generator writes
(``TypedDefault.structured``, what ``constant_value_expression`` takes). The views
and the generated code so show and write one value.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Any

from ..lv_type_codes import (
    INTEGER_TYPE_NAMES,
    REAL_FLOAT_TYPE_NAMES,
    is_boolean_type_name,
    is_string_type_name,
    is_variant_type_name,
)
from ..models import (
    LVType,
    LVTypeKind,
    ScalarValue,
    StructuredValue,
    VariantData,
    unique_names,
)
from ..parser.refnum_value import NULL_REFNUM
from ..path_value import is_path_text
from ..terminal_default import DefaultData
from ..timestamp_value import EPOCH_1904
from .lvnet_value_kind import ValueKind, value_kind
from .type_default_value import (
    DEFAULT_PATH_TEXT,
    EMPTY_PICTURE_TEXT,
    EMPTY_VARIANT_TEXT,
    default_structured_value,
)


@dataclass(frozen=True)
class TypedDefault:
    """A default as a decoded constant of the input's type holds it."""

    display: str
    structured: StructuredValue


def default_fits(value: ScalarValue, lv_type: LVType | None) -> bool:
    """Whether a documented value is a value of the terminal's type."""
    if lv_type is None:
        return False
    if lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        return isinstance(value, int) and not isinstance(value, bool)
    if lv_type.kind != LVTypeKind.PRIMITIVE:
        return False
    underlying = lv_type.underlying_type or ""
    if is_boolean_type_name(underlying):
        return isinstance(value, bool)
    if underlying in INTEGER_TYPE_NAMES:
        return isinstance(value, int) and not isinstance(value, bool)
    if underlying in REAL_FLOAT_TYPE_NAMES:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if underlying == "Path":
        return isinstance(value, str) and is_path_text(value)
    if is_string_type_name(underlying):
        return isinstance(value, str)
    return False


def typed_default(value: DefaultData, lv_type: LVType | None) -> TypedDefault | None:
    """``value`` as a value of ``lv_type``; None when it is not one (or the type
    is not known, or its values are not read here)."""
    if lv_type is None:
        return None
    if is_variant_type_name(lv_type.underlying_type):
        if value != []:
            return None
        return TypedDefault(EMPTY_VARIANT_TEXT, VariantData(None, None))
    if lv_type.underlying_type == "Picture":
        # The empty picture, as an empty Picture constant decodes (``None``).
        return (
            TypedDefault(EMPTY_PICTURE_TEXT, EMPTY_PICTURE_TEXT)
            if value == []
            else None
        )
    if lv_type.underlying_type == "Refnum" and not lv_type.classname:
        # A reference is never saved: its only default is Not a Refnum.
        if value != NULL_REFNUM:
            return None
        return TypedDefault(NULL_REFNUM, NULL_REFNUM)
    if value_kind(lv_type) is ValueKind.CLASS_OBJECT:
        # A class object's only default is its class's default object.
        held = default_structured_value(lv_type)
        return None if value != held else TypedDefault(str(held), held)
    if lv_type.kind == LVTypeKind.ARRAY:
        element = lv_type.element_type
        if not isinstance(value, list) or element is None:
            return None
        return _array(value, element, lv_type.dimensions or 1)
    if lv_type.kind == LVTypeKind.CLUSTER:
        return _cluster(value, lv_type) if isinstance(value, list) else None
    if isinstance(value, list) or not default_fits(value, lv_type):
        return None
    text = _leaf_text(value, lv_type)
    return TypedDefault(text, text)


def _leaf_text(value: ScalarValue, lv_type: LVType) -> str:
    """A scalar as the text a decoded constant of its type holds."""
    underlying = lv_type.underlying_type or ""
    if isinstance(value, str):
        return value if underlying == "Path" else repr(value)
    if underlying in REAL_FLOAT_TYPE_NAMES and not isinstance(value, bool):
        return str(float(value or 0))
    return str(value)


def _array(items: list[Any], element: LVType, depth: int) -> TypedDefault | None:
    parts: list[TypedDefault] = []
    for item in items:
        if depth > 1:
            part = _array(item, element, depth - 1) if isinstance(item, list) else None
        else:
            part = typed_default(item, element)
        if part is None:
            return None
        parts.append(part)
    return TypedDefault(
        "[" + ", ".join(p.display for p in parts) + "]", [p.structured for p in parts]
    )


def _cluster(items: list[Any], lv_type: LVType) -> TypedDefault | None:
    fields = lv_type.fields
    if not fields or len(items) > len(fields):
        return None
    shown: list[str] = []
    held: dict[str, StructuredValue] = {}
    for position, (field, key) in enumerate(
        zip(fields, unique_names(f.name for f in fields))
    ):
        if field.type is None:
            return None
        given = items[position] if position < len(items) else _zero(field.type)
        part = typed_default(given, field.type)
        if part is None:
            return None
        shown.append(f"{key!r}: {part.display}")
        held[key] = part.structured
    return TypedDefault("{" + ", ".join(shown) + "}", held)


def _zero(lv_type: LVType) -> DefaultData:
    """The default of ``lv_type``, in the catalog's form: what a field a cluster
    default leaves out holds. None for a type with no default read here."""
    if lv_type.kind in (LVTypeKind.ARRAY, LVTypeKind.CLUSTER):
        return []
    if lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        return 0
    underlying = lv_type.underlying_type or ""
    if is_variant_type_name(underlying):
        return []
    if is_boolean_type_name(underlying):
        return False
    if underlying in INTEGER_TYPE_NAMES:
        return 0
    if underlying in REAL_FLOAT_TYPE_NAMES:
        return 0.0
    if underlying == "Path":
        return DEFAULT_PATH_TEXT
    if is_string_type_name(underlying):
        return ""
    # A reference or a class object has no catalog form of its own: it holds the
    # default of its type, the same value a cluster default of defaults holds.
    if underlying == "Refnum" and not lv_type.classname:
        return NULL_REFNUM
    if value_kind(lv_type) is ValueKind.CLASS_OBJECT:
        return lv_type.classname or ""
    return None


def is_empty_default(value: DefaultData, lv_type: LVType | None) -> bool:
    """Whether ``value`` is the empty value of ``lv_type``: 0, 0.0, False, an empty
    string, an empty array, a cluster of empty values, an empty Variant or Picture,
    the first item of an enum or ring, the empty path (what LabVIEW holds when it
    stores no value for a path, ``labview-binary-format.md``; Not a Path is a value
    of its own). lvnet writes such a value nowhere. False for no value and for a
    type with no empty value read here."""
    if value is None or lv_type is None:
        return False
    if isinstance(value, list):
        return _empty_list(value, lv_type)
    if lv_type.kind in (LVTypeKind.ARRAY, LVTypeKind.CLUSTER):
        return _empty_text(value)
    if lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        return _empty_scalar(value)
    if lv_type.kind != LVTypeKind.PRIMITIVE:
        return False
    if lv_type.is_timestamp:
        return value == EPOCH_1904
    underlying = lv_type.underlying_type or ""
    if underlying == "Path":
        return value == DEFAULT_PATH_TEXT
    if underlying == "Refnum" and not lv_type.classname:
        return value == NULL_REFNUM
    if is_variant_type_name(underlying):
        return value == EMPTY_VARIANT_TEXT
    if underlying == "Picture":
        return value == EMPTY_PICTURE_TEXT
    if is_string_type_name(underlying):
        return value in ("", "''")
    if (
        is_boolean_type_name(underlying)
        or underlying in INTEGER_TYPE_NAMES
        or underlying in REAL_FLOAT_TYPE_NAMES
    ):
        return _empty_scalar(value)
    return False


def _empty_scalar(value: ScalarValue) -> bool:
    if isinstance(value, bool):
        return value is False
    if isinstance(value, (int, float)):
        return value == 0
    return value in ("0", "False", "0.0")


def _empty_text(value: ScalarValue) -> bool:
    """An array or cluster default held as its display text."""
    if not isinstance(value, str):
        return False
    try:
        data = ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return False
    return _empty_data(data)


def _empty_data(data: object) -> bool:
    if isinstance(data, dict):
        return all(_empty_data(x) for x in data.values())
    if isinstance(data, (list, tuple)):
        return all(_empty_data(x) for x in data)
    return data in (0, 0.0, False, "", None)


def _empty_list(items: list[Any], lv_type: LVType) -> bool:
    if lv_type.kind == LVTypeKind.ARRAY:
        return not items
    if lv_type.kind == LVTypeKind.CLUSTER:
        fields = lv_type.fields
        if not fields or len(items) > len(fields):
            return False
        return all(
            f.type is not None
            and (i >= len(items) or is_empty_default(items[i], f.type))
            for i, f in enumerate(fields)
        )
    return not items and (
        is_variant_type_name(lv_type.underlying_type)
        or lv_type.underlying_type == "Picture"
    )
