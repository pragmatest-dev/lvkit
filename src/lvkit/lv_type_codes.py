"""Facts about LabVIEW's type codes, read from pylabview's enums.

A type descriptor names its type by a ``TD_FULL_TYPE`` code and a refnum names its
kind by a ``REFNUM_TYPE`` code. The groups here say which names are the same wire
type stored differently (a Boolean in 8 or 16 bits, a String as a length-prefixed
run, a C string or a Pascal string), so every consumer that decides by type asks
the one group.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pylabview.LVdatatype as _lv_datatype  # type: ignore[import-untyped]

if TYPE_CHECKING:
    from .models import LVType

TD_FULL_TYPE = _lv_datatype.TD_FULL_TYPE
REFNUM_TYPE = _lv_datatype.REFNUM_TYPE
MEASURE_DATA_FLAVOR = _lv_datatype.MEASURE_DATA_FLAVOR
TAG_TYPE = _lv_datatype.TAG_TYPE

BOOLEAN_TYPE_NAMES: frozenset[str] = frozenset(
    {TD_FULL_TYPE.Boolean.name, TD_FULL_TYPE.BooleanU16.name}
)

STRING_TYPE_NAMES: frozenset[str] = frozenset(
    {
        TD_FULL_TYPE.String.name,
        TD_FULL_TYPE.String2.name,
        TD_FULL_TYPE.CString.name,
        TD_FULL_TYPE.PasString.name,
        TD_FULL_TYPE.SubString.name,
    }
)

INTEGER_TYPE_NAMES: frozenset[str] = frozenset(
    member.name
    for member in (
        TD_FULL_TYPE.NumInt8,
        TD_FULL_TYPE.NumInt16,
        TD_FULL_TYPE.NumInt32,
        TD_FULL_TYPE.NumInt64,
        TD_FULL_TYPE.NumUInt8,
        TD_FULL_TYPE.NumUInt16,
        TD_FULL_TYPE.NumUInt32,
        TD_FULL_TYPE.NumUInt64,
    )
)

FLOAT_TYPE_NAMES: frozenset[str] = frozenset(
    member.name
    for member in (
        TD_FULL_TYPE.NumFloat32,
        TD_FULL_TYPE.NumFloat64,
        TD_FULL_TYPE.NumFloatExt,
        TD_FULL_TYPE.NumComplex64,
        TD_FULL_TYPE.NumComplex128,
        TD_FULL_TYPE.NumComplexExt,
        TD_FULL_TYPE.UnitFloat32,
        TD_FULL_TYPE.UnitFloat64,
        TD_FULL_TYPE.UnitFloatExt,
        TD_FULL_TYPE.UnitComplex64,
        TD_FULL_TYPE.UnitComplex128,
        TD_FULL_TYPE.UnitComplexExt,
    )
)
# The complex numbers among them, with or without a unit.
COMPLEX_TYPE_NAMES: frozenset[str] = frozenset(
    member.name
    for member in (
        TD_FULL_TYPE.NumComplex64,
        TD_FULL_TYPE.NumComplex128,
        TD_FULL_TYPE.NumComplexExt,
        TD_FULL_TYPE.UnitComplex64,
        TD_FULL_TYPE.UnitComplex128,
        TD_FULL_TYPE.UnitComplexExt,
    )
)
# The real floating-point numbers (SGL, DBL, EXT), with or without a unit.
REAL_FLOAT_TYPE_NAMES: frozenset[str] = FLOAT_TYPE_NAMES - COMPLEX_TYPE_NAMES

# Every number type: integers, floating-point and complex numbers (with or
# without a unit), the unsigned integers an enum or ring is stored as
# (``UnitUInt8/16/32``, which pylabview names ``EB``/``EW``/``EL``), and
# fixed-point numbers.
NUMERIC_TYPE_NAMES: frozenset[str] = (
    INTEGER_TYPE_NAMES
    | FLOAT_TYPE_NAMES
    | frozenset(
        member.name
        for member in (
            TD_FULL_TYPE.UnitUInt8,
            TD_FULL_TYPE.UnitUInt16,
            TD_FULL_TYPE.UnitUInt32,
            TD_FULL_TYPE.FixedPoint,
            TD_FULL_TYPE.ComplexFixedPt,
        )
    )
)

# The bytes one value of each integer / floating-point type takes when flattened.
INTEGER_BYTE_WIDTHS: dict[str, int] = {
    TD_FULL_TYPE.NumInt8.name: 1,
    TD_FULL_TYPE.NumInt16.name: 2,
    TD_FULL_TYPE.NumInt32.name: 4,
    TD_FULL_TYPE.NumInt64.name: 8,
    TD_FULL_TYPE.NumUInt8.name: 1,
    TD_FULL_TYPE.NumUInt16.name: 2,
    TD_FULL_TYPE.NumUInt32.name: 4,
    TD_FULL_TYPE.NumUInt64.name: 8,
}
SIGNED_INTEGER_TYPE_NAMES: frozenset[str] = frozenset(
    {
        TD_FULL_TYPE.NumInt8.name,
        TD_FULL_TYPE.NumInt16.name,
        TD_FULL_TYPE.NumInt32.name,
        TD_FULL_TYPE.NumInt64.name,
    }
)
# The unsigned integers with a unit (an enum or ring is stored as one): flattened
# like the plain unsigned integer of the same width.
UNIT_UINT_BYTE_WIDTHS: dict[str, int] = {
    TD_FULL_TYPE.UnitUInt8.name: 1,
    TD_FULL_TYPE.UnitUInt16.name: 2,
    TD_FULL_TYPE.UnitUInt32.name: 4,
}


def is_boolean_type_name(type_name: str | None) -> bool:
    """Whether ``type_name`` is a Boolean (stored in 8 or 16 bits)."""
    return type_name in BOOLEAN_TYPE_NAMES


def is_string_type_name(type_name: str | None) -> bool:
    """Whether ``type_name`` is a string (however it is stored)."""
    return type_name in STRING_TYPE_NAMES


VARIANT_TYPE_NAMES: frozenset[str] = frozenset({"LVVariant", "Variant"})


def is_variant_type_name(type_name: str | None) -> bool:
    """Whether ``type_name`` is a Variant."""
    return type_name in VARIANT_TYPE_NAMES


def is_numeric_type_name(type_name: str | None) -> bool:
    """Whether ``type_name`` is a number of any kind (integer, floating-point,
    complex, fixed-point, with or without a unit)."""
    return type_name in NUMERIC_TYPE_NAMES


def is_int32_type_name(type_name: str | None) -> bool:
    """Whether ``type_name`` is a signed 32-bit integer."""
    return type_name == TD_FULL_TYPE.NumInt32.name


def is_integer_type_name(type_name: str | None) -> bool:
    """Whether ``type_name`` is a signed or unsigned integer."""
    return type_name in INTEGER_TYPE_NAMES


# A physical quantity (a number with a unit) flattens as the plain number it
# wraps; the unit type's name maps to that number's.
_PLAIN_NUMBER: dict[str, str] = {
    TD_FULL_TYPE.UnitFloat32.name: TD_FULL_TYPE.NumFloat32.name,
    TD_FULL_TYPE.UnitFloat64.name: TD_FULL_TYPE.NumFloat64.name,
    TD_FULL_TYPE.UnitFloatExt.name: TD_FULL_TYPE.NumFloatExt.name,
    TD_FULL_TYPE.UnitComplex64.name: TD_FULL_TYPE.NumComplex64.name,
    TD_FULL_TYPE.UnitComplex128.name: TD_FULL_TYPE.NumComplex128.name,
    TD_FULL_TYPE.UnitComplexExt.name: TD_FULL_TYPE.NumComplexExt.name,
}


def plain_number_name(type_name: str) -> str:
    """The number type a value of ``type_name`` flattens as: the plain number
    inside a unit type, else ``type_name`` itself."""
    return _PLAIN_NUMBER.get(type_name, type_name)


# The bytes one value of each floating-point type takes when flattened: SGL 4,
# DBL 8, EXT 16; a complex number holds two of its real parts; a unit type takes
# the width of the plain number it wraps.
_PLAIN_FLOAT_BYTE_WIDTHS: dict[str, int] = {
    TD_FULL_TYPE.NumFloat32.name: 4,
    TD_FULL_TYPE.NumFloat64.name: 8,
    TD_FULL_TYPE.NumFloatExt.name: 16,
    TD_FULL_TYPE.NumComplex64.name: 8,
    TD_FULL_TYPE.NumComplex128.name: 16,
    TD_FULL_TYPE.NumComplexExt.name: 32,
}
FLOAT_BYTE_WIDTHS: dict[str, int] = {
    name: _PLAIN_FLOAT_BYTE_WIDTHS[plain_number_name(name)]
    for name in sorted(FLOAT_TYPE_NAMES)
}


def unit_number_name(type_name: str) -> str | None:
    """The number with units that wraps the plain number ``type_name``, ``None``
    when ``type_name`` is no plain number a unit can be on."""
    for unit_name, plain_name in _PLAIN_NUMBER.items():
        if plain_name == type_name:
            return unit_name
    return None


def is_unit_number_name(type_name: str | None) -> bool:
    """Whether ``type_name`` is a floating-point or complex number with a unit."""
    return type_name in _PLAIN_NUMBER


def is_float_type_name(type_name: str | None) -> bool:
    """Whether ``type_name`` is a floating-point or complex number, with or
    without a unit."""
    return type_name in FLOAT_TYPE_NAMES


def type_descriptor_code(lv_type: LVType) -> int | None:
    """The type-descriptor code LabVIEW records for ``lv_type`` (its
    ``TD_FULL_TYPE``: 0x03 I32, 0x30 String, 0x40 Array, 0x50 Cluster, ...), or
    None when its descriptor name is not one."""
    name = lv_type.underlying_type
    if name is None or name not in TD_FULL_TYPE.__members__:
        return None
    return int(TD_FULL_TYPE[name].value)
