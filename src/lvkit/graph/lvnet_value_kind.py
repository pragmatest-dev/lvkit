"""Which constructor writes a value of a type (spec §10.3).

The writer and the reader of a value decide by the type, in this order, which is the
order the code generator writes a constant by (``codegen.constant_value``); the text
of a value never decides.
"""

from __future__ import annotations

from enum import Enum, auto

from ..lv_type_codes import COMPLEX_TYPE_NAMES, is_variant_type_name, plain_number_name
from ..measure_data import measure_data_value_type
from ..models import LVType, LVTypeKind, _is_canonical_error_cluster


class ValueKind(Enum):
    CLASS_OBJECT = auto()
    PICTURE = auto()
    VARIANT = auto()
    TIMESTAMP = auto()
    WAVEFORM = auto()
    ERROR = auto()
    CLUSTER = auto()
    ARRAY = auto()
    SET = auto()
    MAP = auto()
    FIXED_POINT = auto()
    COMPLEX = auto()
    ENUM = auto()
    SCALAR = auto()


_CLUSTER_KINDS = (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF)


def value_kind(lv_type: LVType) -> ValueKind:
    """The constructor family of a value of ``lv_type``."""
    underlying = lv_type.underlying_type or ""
    if lv_type.kind == LVTypeKind.CLASS or (
        underlying == "Refnum" and lv_type.classname
    ):
        return ValueKind.CLASS_OBJECT
    if underlying == "Picture":
        return ValueKind.PICTURE
    if is_variant_type_name(underlying):
        return ValueKind.VARIANT
    if lv_type.is_timestamp:
        return ValueKind.TIMESTAMP
    if (
        underlying == "MeasureData"
        and measure_data_value_type(lv_type.measure_flavor) is not None
    ):
        return ValueKind.WAVEFORM
    if lv_type.kind in _CLUSTER_KINDS and lv_type.fields is not None:
        if _is_canonical_error_cluster(lv_type):
            return ValueKind.ERROR
        return ValueKind.CLUSTER
    if lv_type.kind == LVTypeKind.ARRAY and lv_type.element_type is not None:
        return ValueKind.ARRAY
    if underlying == "Set":
        return ValueKind.SET
    if underlying == "Map":
        return ValueKind.MAP
    if lv_type.fixed_point is not None:
        return ValueKind.FIXED_POINT
    if plain_number_name(underlying) in COMPLEX_TYPE_NAMES:
        return ValueKind.COMPLEX
    if lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING) or lv_type.values:
        return ValueKind.ENUM
    return ValueKind.SCALAR
