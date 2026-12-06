"""The default value of a type, and whether a decoded value is it.

A decoded value (``StructuredValue``) is the text of a scalar, a ``dict`` by field
name for a cluster, a ``list`` for an array. ``default_structured_value`` is the
value LabVIEW holds for a type that is given none: the zero of a number, an enum or
ring, ``False``, the empty string, the empty path, an empty array, a cluster of its
fields' defaults. A type whose default this does not read has none, so a value of it
is written in full and is never taken for the default.
"""

from __future__ import annotations

from ..lv_type_codes import (
    COMPLEX_TYPE_NAMES,
    INTEGER_TYPE_NAMES,
    REAL_FLOAT_TYPE_NAMES,
    is_boolean_type_name,
    is_string_type_name,
    is_variant_type_name,
    plain_number_name,
)
from ..models import (
    ComplexValue,
    LVType,
    LVTypeKind,
    StructuredValue,
    VariantData,
    unique_names,
)
from ..parser.refnum_value import (
    NULL_REFNUM,
    TAG_REFNUM_TYPES,
    contains_reference,
    holds_handle,
)
from ..timestamp_value import EPOCH_1904
from .lvnet_value_kind import ValueKind, value_kind

# A string leaf is the text's ``repr``; a Path control's default is the absolute
# path with no component.
DEFAULT_PATH_TEXT = 'Path("/")'
# An empty Picture decodes to this text (``parser.vi._decode_element``).
EMPTY_PICTURE_TEXT = "None"
# An empty Variant is shown as this text (``parser.vi._decode_variant``).
EMPTY_VARIANT_TEXT = "Variant()"

_ZERO_INTEGER = "0"
_ZERO_REAL = "0.0"
_FALSE = "False"
_EMPTY_STRING = "''"


def default_structured_value(lv_type: LVType | None) -> StructuredValue:
    """The decoded value ``lv_type`` holds by default, or None when its default is
    not read here."""
    if lv_type is None:
        return None
    if value_kind(lv_type) is ValueKind.CLASS_OBJECT:
        return lv_type.classname or ""
    kind = lv_type.kind
    if kind == LVTypeKind.ARRAY:
        return []
    if kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        return _ZERO_INTEGER
    if kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF):
        return _default_cluster(lv_type)
    if kind == LVTypeKind.CLASS or (
        lv_type.underlying_type == "Refnum" and lv_type.classname
    ):
        return lv_type.classname  # the class's default object, as its class text
    if kind != LVTypeKind.PRIMITIVE:
        return None
    if lv_type.underlying_type in ("Set", "Map"):
        return []
    if lv_type.is_timestamp:
        return EPOCH_1904
    underlying = lv_type.underlying_type or ""
    if holds_handle(lv_type):
        return NULL_REFNUM
    if underlying == "Tag" or (
        underlying == "Refnum" and lv_type.ref_type in TAG_REFNUM_TYPES
    ):
        return _EMPTY_STRING  # a tag refnum is stored as its (empty) name
    if is_variant_type_name(underlying):
        return VariantData(None, None)
    if underlying == "Picture":
        return EMPTY_PICTURE_TEXT
    if plain_number_name(underlying) in COMPLEX_TYPE_NAMES:
        return ComplexValue(_ZERO_REAL, _ZERO_REAL)
    return _default_scalar(underlying)


def fixed_default(lv_type: LVType | None) -> StructuredValue:
    """What an input of ``lv_type`` holds when nothing is wired, because its type
    fixes it: a reference is never saved, so it is Not a Refnum, and an error
    cluster input is no error. None for any other type."""
    if lv_type is None:
        return None
    if value_kind(lv_type) is ValueKind.ERROR or holds_handle(lv_type):
        return default_structured_value(lv_type)
    return None


def unstored_default(lv_type: LVType | None) -> StructuredValue:
    """What a control of ``lv_type`` that saves no value holds: what its type fixes
    (``fixed_default``), a class object's default object, a Picture the empty
    Picture and a type that holds a reference or a class object anywhere (a cluster
    or array of them) its default, since a reference is never saved; None for any
    other type, whose unrecorded default stays unrecorded."""
    fixed = fixed_default(lv_type)
    if fixed is not None or lv_type is None:
        return fixed
    if value_kind(lv_type) not in (
        ValueKind.CLASS_OBJECT,
        ValueKind.PICTURE,
    ) and not contains_reference(lv_type):
        return None
    return default_structured_value(lv_type)


def holds_default_value(value: object, lv_type: LVType | None) -> bool:
    """Whether ``value``, decoded for ``lv_type``, is that type's default."""
    default = default_structured_value(lv_type)
    return default is not None and value == default


def _default_cluster(lv_type: LVType) -> StructuredValue:
    fields = lv_type.fields
    if not fields:
        return None
    held: dict[str, StructuredValue] = {}
    for field, key in zip(fields, unique_names(f.name for f in fields), strict=True):
        default = default_structured_value(field.type)
        if default is None:
            return None
        held[key] = default
    return held


def _default_scalar(underlying: str) -> StructuredValue:
    if is_boolean_type_name(underlying):
        return _FALSE
    if underlying in INTEGER_TYPE_NAMES:
        return _ZERO_INTEGER
    if underlying in REAL_FLOAT_TYPE_NAMES:
        return _ZERO_REAL
    if is_string_type_name(underlying):
        return _EMPTY_STRING
    if underlying == "Path":
        return DEFAULT_PATH_TEXT
    return None
