"""The default data space of a VI: the values it stores outside the diagram.

A VI saved by LabVIEW 9.0 keeps the value of a block-diagram constant, and the
default of a front-panel control, in its default data (``DFDS``) as a
``DataFill`` per data-space type. The object names its type with ``tdOffset``;
the VI's ``TM80`` section adds ``IndexShift`` to turn that into the ``DataFill``
``TypeID``. A type the section marks ``TMFBit11`` has no ``DataFill``: its value
is the type's default.

This module reads that space once (:func:`read_default_data_space`) and turns a
``DataFill`` into the bytes the diagram's ``ConstValue`` / the control's
``DefaultData`` would carry (:func:`flatten_data_fill`), so the decoders that
read those fields read these values unchanged.
"""

from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import NamedTuple

from ..lv_type_codes import (
    FLOAT_BYTE_WIDTHS,
    INTEGER_BYTE_WIDTHS,
    UNIT_UINT_BYTE_WIDTHS,
    is_variant_type_name,
)
from ..models import LVType, LVTypeKind
from ..refnum_kinds import refnum_head
from ..text_encoding import xml_text_encoding
from .refnum_value import contains_reference, holds_handle
from .utils import saved_version

# The TM80 flag that marks a type whose value is its default (no DataFill).
_DEFAULT_VALUE_FLAG = "TMFBit11"

# How pylabview writes a NaN, with its bits: ``nan (0x7FFFFFFFFFFFFFFF)``.
_NAN_BITS = re.compile(r"nan \(0x([0-9A-Fa-f]+)\)")

# The bits pylabview writes in brackets after a float whose text cannot say them.
_HEX_BITS = re.compile(r"\((0x[0-9A-Fa-f]+)\)\s*$")

# IEEE 754 binary128 (an extended-precision number's flattened form).
_EXTENDED_FRACTION_BITS = 112
_EXTENDED_BIAS = 16383
_EXTENDED_MAX_EXPONENT = 16383
_EXTENDED_MIN_EXPONENT = -16382

# The first LabVIEW version whose front panel leaves out a control's default when it
# is the type's.
_UNSAVED_DEFAULT_SINCE = (8, 6)

_SCALAR_FORMATS: dict[str, str] = {
    "I8": ">b",
    "I16": ">h",
    "I32": ">i",
    "I64": ">q",
    "U8": ">B",
    "U16": ">H",
    "U32": ">I",
    "U64": ">Q",
    "SGL": ">f",
    "DBL": ">d",
}

# The path types (absolute, relative, empty start path) read as bytes.
_PATH_TYPES = ("0", "1", "2")

_EMPTY_VARIANT = bytes.fromhex("0900800000000001000400000001000000000000")

# A byte written as a character reference inside a DataFill string.
_BYTE_REFERENCE = re.compile(r"&#(?:x([0-9a-fA-F]{1,2})|([0-9]{1,3}));")


class FlatFill(NamedTuple):
    """A ``DataFill`` as bytes, or the tag that kept it from being read."""

    data: bytes | None
    unsupported_tag: str | None


class ObjectValue(NamedTuple):
    """The stored value of one constant or control: its bytes (hex text) or, when
    it has none, why."""

    value_hex: str | None
    gap: str | None


class _UnsupportedTag(Exception):
    def __init__(self, tag: str) -> None:
        super().__init__(tag)
        self.tag = tag


@dataclass
class DefaultDataSpace:
    """What a VI's default data holds, by data-space ``TypeID``.

    ``index_shift`` is None for a VI whose ``TM80`` section is not decoded (or
    absent); no object of such a VI can be looked up.
    """

    index_shift: int | None = None
    fills: dict[int, ET.Element] = field(default_factory=dict)
    default_value_types: frozenset[int] = frozenset()
    # True for a VI saved by LabVIEW 8.6 or later (or one whose data space records no
    # version): a front-panel control with neither
    # a ``DefaultData`` nor a ``tdOffset`` holds its type's default (a VI from
    # LabVIEW 10.0 on stores a ``DefaultData`` only for a default that differs:
    # 0 of 522 stored defaults in 300 VIs hold the type's; where a 9.0 VI has both a
    # ``DefaultData`` and a ``DataFill``, the controls without a ``DefaultData``
    # hold the type's default in 410 of 410). False for an older VI and for a VI
    # with no data space at all (its version is not known): such a control is not
    # known to hold it.
    unsaved_is_type_default: bool = False
    encoding: str = "cp1252"

    def type_id_of(self, td_offset: str | None) -> int | None:
        """The data-space ``TypeID`` of the object whose ``tdOffset`` text
        (hex) is ``td_offset``; None when the object has none or the VI's
        ``IndexShift`` is not known."""
        if td_offset is None or self.index_shift is None:
            return None
        try:
            return int(td_offset, 16) + self.index_shift
        except ValueError:
            return None

    def ring_item_values(self, ring_td_offset: str | None) -> list[int]:
        """A ring's item values, from the slot its ``ringTdOffset`` (hex text)
        names: a Cluster of two arrays, the first one U32 per item (always 0 in
        the saved data, so it carries no value) and the second the item values,
        empty for a ring numbered 0, 1, 2, ... ``[]`` when the ring names no
        slot, the slot holds no such Cluster, or a value is not an integer."""
        type_id = self.type_id_of(ring_td_offset)
        fill = self.fills.get(type_id) if type_id is not None else None
        cluster = fill.find("Cluster") if fill is not None else None
        arrays = cluster.findall("Array") if cluster is not None else []
        if len(arrays) != 2:
            return []
        values: list[int] = []
        for element in arrays[1]:
            if element.tag == "dim":
                continue
            if _SCALAR_FORMATS.get(element.tag, "f")[-1] not in "bhiqBHIQ":
                return []
            try:
                values.append(int((element.text or "").strip()))
            except ValueError:
                return []
        return values

    def constant_value(
        self,
        td_offset: str | None,
        lv_type: LVType | None,
    ) -> ObjectValue:
        """The value of a block-diagram constant: its ``DataFill``, or, for a
        type the VI marks as holding its default, the default of ``lv_type``."""
        type_id = self.type_id_of(td_offset)
        if type_id is None:
            return ObjectValue(None, None)
        return self._value_at(type_id, lv_type)

    def control_value(
        self,
        td_offset: str | None,
        lv_type: LVType | None,
    ) -> ObjectValue:
        """The default of a front-panel control that carries no ``DefaultData``:
        the value its ``tdOffset`` names, read as a constant's is; with no
        ``tdOffset``, in a VI that holds an unsaved default as its type's
        (``unsaved_is_type_default``), the empty value of ``lv_type``. A type that
        holds a refnum or a class instance has no value to default to (a
        reference is never saved). No value and no reason otherwise."""
        if td_offset is not None:
            return self.constant_value(td_offset, lv_type)
        if not self.unsaved_is_type_default or contains_reference(lv_type):
            return ObjectValue(None, None)
        return _empty_value(lv_type)

    def _value_at(self, type_id: int, lv_type: LVType | None) -> ObjectValue:
        """The value stored at data-space ``type_id``: its ``DataFill``; with none, the
        default of ``lv_type`` when the type is marked as holding its default;
        else the reason it has no value."""
        fill = self.fills.get(type_id)
        if fill is None and type_id not in self.default_value_types:
            return ObjectValue(
                None, f"no value in its default data for data-space type {type_id}"
            )
        if fill is not None:
            flat = flatten_data_fill(fill, self.encoding)
            if flat.data is None:
                return ObjectValue(None, f"the default-data tag {flat.unsupported_tag}")
            return ObjectValue(flat.data.hex(), None)
        return _empty_value(lv_type)


def _empty_value(lv_type: LVType | None) -> ObjectValue:
    """The empty value of ``lv_type`` as an object's value, or the reason it has
    none (a class value, a tag refnum)."""
    default = type_default_bytes(lv_type)
    if default is None:
        return ObjectValue(None, f"the default of a {_type_label(lv_type)}")
    return ObjectValue(default.hex(), None)


def iter_data_fills(root: ET.Element) -> list[tuple[int, ET.Element]]:
    """Every ``DataFill`` of the dataspace XML as ``(TypeID, element)``, in
    document order."""
    fills: list[tuple[int, ET.Element]] = []
    for fill in root.iter("DataFill"):
        raw = fill.get("TypeID")
        if raw is None:
            continue
        try:
            fills.append((int(raw), fill))
        except ValueError:
            continue
    return fills


def read_index_shift(root: ET.Element) -> int | None:
    """The ``TM80`` ``IndexShift`` of the dataspace XML (what to add to an
    object's ``tdOffset`` to get its ``DataFill`` ``TypeID``), or None."""
    section = root.find("TM80/Section")
    if section is None:
        return None
    raw = section.get("IndexShift")
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _unsaved_default_is_type_default(root: ET.Element) -> bool:
    """Whether the VI was saved by LabVIEW 8.6 or later (its ``vers`` version);
    True when the VI records none."""
    saved = saved_version(root)
    return saved is None or saved >= _UNSAVED_DEFAULT_SINCE


def _default_tmis(root: ET.Element) -> frozenset[int]:
    """Every type of every ``TM80`` section that holds its default (no ``DataFill``)."""
    tmis: set[int] = set()
    for section in root.findall("TM80/Section"):
        try:
            shift = int(section.get("IndexShift", ""))
        except ValueError:
            continue
        for position, client in enumerate(section.findall("Client")):
            if client.get(_DEFAULT_VALUE_FLAG) == "1":
                tmis.add(position + shift)
    return frozenset(tmis)


def read_default_data_space(root: ET.Element) -> DefaultDataSpace:
    """The default data space of the dataspace XML ``root``."""
    shift = read_index_shift(root)
    return DefaultDataSpace(
        index_shift=shift,
        fills={type_id: fill for type_id, fill in iter_data_fills(root)},
        default_value_types=_default_tmis(root),
        unsaved_is_type_default=_unsaved_default_is_type_default(root),
        encoding=xml_text_encoding(root),
    )


def flatten_data_fill(fill: ET.Element, encoding: str = "cp1252") -> FlatFill:
    """The bytes a ``DataFill`` flattens to: big-endian numbers, a Boolean as one
    byte, a String as a 4-byte length then its bytes, an Array as a 4-byte size
    per dimension then its elements, a Cluster as its fields in order.

    A tag that is not one of those gives ``FlatFill(None, tag)``."""
    children = list(fill)
    if len(children) != 1:
        return FlatFill(None, "DataFill" if not children else "DataFill (several)")
    try:
        return FlatFill(_flatten(children[0], encoding), None)
    except _UnsupportedTag as unsupported:
        return FlatFill(None, unsupported.tag)


def _flatten(el: ET.Element, encoding: str) -> bytes:
    tag = el.tag
    text = (el.text or "").strip()
    scalar = _SCALAR_FORMATS.get(tag)
    if scalar is not None:
        try:
            if tag in ("SGL", "DBL"):
                nan_bits = _NAN_BITS.fullmatch(text)
                if nan_bits is not None:
                    width = 4 if tag == "SGL" else 8
                    return int(nan_bits.group(1), 16).to_bytes(width, "big")
                return struct.pack(scalar, float(text or "0"))
            return struct.pack(scalar, int(text or "0"))
        except (ValueError, struct.error):
            raise _UnsupportedTag(tag) from None
    if tag == "EXT":
        return _extended_bytes(text)
    if tag == "Boolean":
        return b"\x01" if text not in ("", "0") else b"\x00"
    if tag == "String":
        raw = string_bytes(el.text or "", encoding)
        return struct.pack(">I", len(raw)) + raw
    if tag == "EB":
        return _pack_enum(el, ">B")
    if tag == "EW":
        return _pack_enum(el, ">H")
    if tag == "EL":
        return _pack_enum(el, ">I")
    if tag == "Path":
        return _path_bytes(el, encoding)
    if tag in ("Cluster", "SpecialDSTMCluster", "TypeDef"):
        return b"".join(_flatten(child, encoding) for child in el)
    if tag == "Array":
        dims = el.findall("dim")
        if not dims:
            raise _UnsupportedTag("Array of no dimensions")
        out = b""
        for dim in dims:
            out += struct.pack(">I", int((dim.text or "0").strip() or "0"))
        for child in el:
            if child.tag != "dim":
                out += _flatten(child, encoding)
        return out
    raise _UnsupportedTag(tag)


def _extended_bytes(text: str) -> bytes:
    """An extended-precision number as the 16 bytes it flattens to (IEEE 754
    binary128, big-endian; NI's "Flattened Data" page). The DataFill text is the
    value to 39 significant digits, which is more than binary128 holds, so the
    nearest binary128 to the text is the stored value; a NaN is written with its
    bits (``nan (0x...)``) and is taken from them."""
    bits_text = _HEX_BITS.search(text)
    if bits_text is not None:
        return int(bits_text.group(1), 16).to_bytes(16, "big")
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise _UnsupportedTag("EXT") from None
    sign = 1 if value.is_signed() else 0
    if value.is_nan():
        return ((0x7FFF << 112) | (1 << 111)).to_bytes(16, "big")
    if value.is_infinite():
        return ((sign << 127) | (0x7FFF << 112)).to_bytes(16, "big")
    if value == 0:
        return (sign << 127).to_bytes(16, "big")
    exact = abs(Fraction(value))
    exponent = exact.numerator.bit_length() - exact.denominator.bit_length()
    if exact < Fraction(2) ** exponent:
        exponent -= 1
    exponent = max(exponent, _EXTENDED_MIN_EXPONENT)
    scaled = exact / Fraction(2) ** (exponent - _EXTENDED_FRACTION_BITS)
    significand = round(scaled)
    if significand >= 1 << (_EXTENDED_FRACTION_BITS + 1):
        significand >>= 1
        exponent += 1
    if exponent > _EXTENDED_MAX_EXPONENT:
        return ((sign << 127) | (0x7FFF << 112)).to_bytes(16, "big")
    if significand < 1 << _EXTENDED_FRACTION_BITS:
        biased = 0
    else:
        biased = exponent + _EXTENDED_BIAS
    fraction = significand & ((1 << _EXTENDED_FRACTION_BITS) - 1)
    return ((sign << 127) | (biased << 112) | fraction).to_bytes(16, "big")


def _pack_enum(el: ET.Element, fmt: str) -> bytes:
    try:
        return struct.pack(fmt, int((el.text or "0").strip() or "0"))
    except (ValueError, struct.error):
        raise _UnsupportedTag(el.tag) from None


def _path_bytes(el: ET.Element, encoding: str) -> bytes:
    """A saved path: ``PTH0``, the length of the rest, the path type and the
    component count (2 bytes each), then each component as a length byte and its
    bytes."""
    if el.get("Ident") != "PTH0" or el.get("TpVal") not in _PATH_TYPES:
        raise _UnsupportedTag("Path")
    try:
        path_type = int(el.get("TpVal", ""))
        body = struct.pack(">HH", path_type, len(el.findall("String")))
        for component in el.findall("String"):
            raw = string_bytes(component.text or "", encoding)
            body += struct.pack(">B", len(raw)) + raw
    except (ValueError, struct.error):
        raise _UnsupportedTag("Path") from None
    return b"PTH0" + struct.pack(">I", len(body)) + body


def string_bytes(text: str, encoding: str) -> bytes:
    """A DataFill string as bytes: a character reference is the byte it names,
    any other character is encoded with the VI's text encoding."""
    out = bytearray()
    position = 0
    try:
        for match in _BYTE_REFERENCE.finditer(text):
            out += text[position : match.start()].encode(encoding)
            hex_digits, decimal = match.groups()
            out.append(int(hex_digits, 16) if hex_digits else int(decimal))
            position = match.end()
        out += text[position:].encode(encoding)
    except (UnicodeEncodeError, ValueError):
        raise _UnsupportedTag("String") from None
    return bytes(out)


def holds_type_default(data: bytes | None, lv_type: LVType | None) -> bool:
    """Whether ``data``, a value of ``lv_type`` as the VI stores it, is that
    type's default. False when either is not known."""
    default = type_default_bytes(lv_type)
    return data is not None and default is not None and data == default


def type_default_bytes(lv_type: LVType | None) -> bytes | None:
    """The bytes of the default value of ``lv_type``: zero for a number, one zero
    byte for a Boolean, an empty String, an Array with every dimension 0, a
    Cluster of such. None for any other type."""
    if lv_type is None:
        return None
    if lv_type.kind == LVTypeKind.ARRAY:
        return b"\x00\x00\x00\x00" * (lv_type.dimensions or 1)
    if lv_type.kind == LVTypeKind.CLUSTER:
        if lv_type.fields is None:
            return None
        parts = [type_default_bytes(f.type) for f in lv_type.fields]
        if any(part is None for part in parts):
            return None
        return b"".join(part for part in parts if part is not None)
    if lv_type.kind not in (LVTypeKind.PRIMITIVE, LVTypeKind.ENUM, LVTypeKind.RING):
        return None
    name = lv_type.underlying_type
    if name == "Boolean":
        return b"\x00"
    if name == "String":
        return b"\x00\x00\x00\x00"
    if holds_handle(lv_type):
        # A session reference is never saved, so a refnum constant is Not a
        # Refnum: handle 0. Of the refnum constants (no class, no tag) the
        # corpus pairs with a TMFBit11 type, 24 of 24 hold handle 0.
        return b"\x00\x00\x00\x00"
    if lv_type.is_timestamp:
        # The default timestamp is 1904-01-01 00:00:00 UTC: an i64 whole-second
        # count and a u64 fraction of a second, both 0 (NI, "How LabVIEW Stores
        # Data in Memory").
        return b"\x00" * 16
    if name == "Path":
        # An empty path: PTH0, a 4-byte body of path type 0 and 0 components.
        # Of the Path constants with a TMFBit11 type, 34 of 34 hold exactly these
        # 12 bytes.
        return b"PTH0\x00\x00\x00\x04\x00\x00\x00\x00"
    if is_variant_type_name(name):
        # An empty Variant: no value and no attributes. Of the Variant constants
        # with a TMFBit11 type, 45 of 45 hold exactly these 20 bytes.
        return _EMPTY_VARIANT
    width = (
        INTEGER_BYTE_WIDTHS.get(name or "")
        or UNIT_UINT_BYTE_WIDTHS.get(name or "")
        or FLOAT_BYTE_WIDTHS.get(name or "")
    )
    return b"\x00" * width if width else None


def _type_label(lv_type: LVType | None) -> str:
    if lv_type is None:
        return "type that is not known"
    if lv_type.underlying_type == "Refnum" and lv_type.classname:
        return f"class value of {lv_type.classname}"
    if lv_type.underlying_type == "Refnum" and lv_type.ref_type:
        return refnum_head(lv_type.ref_type, lv_type.server_class)
    return lv_type.underlying_type or str(lv_type.kind.value)
