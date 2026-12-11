"""A ``DataFill`` of a VI's default data flattens to the bytes a stored value
has, so the decoders of ``ConstValue`` / ``DefaultData`` read it unchanged. A tag
whose bytes are not proven is reported, never guessed."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import replace

import pytest

from lvkit.codegen.data_files import array_typecode
from lvkit.lv_type_codes import FLOAT_TYPE_NAMES
from lvkit.models import LVType, LVTypeKind, ValuesNotKept
from lvkit.parser import vi
from lvkit.parser.data_fill import (
    DefaultDataSpace,
    flatten_data_fill,
    read_default_data_space,
    type_default_bytes,
)
from lvkit.parser.vi import _fixed_element_width
from tests.native_vi import array, scalar

SHIFT = 2


def _space(*slots: tuple[str, str | None]) -> DefaultDataSpace:
    """The data space of ``slots``: the n-th is the data-space type ``SHIFT + n``,
    a ``DataFill`` of the given XML or, when that is None, a type that holds its
    default (``TMFBit11``)."""
    clients = "".join(
        '<Client TMFBit11="1" TMFBit13="1" />'
        if fill is None
        else '<Client TMFBit13="1" />'
        for _, fill in slots
    )
    fills = "".join(
        f'<DataFill TypeID="{SHIFT + n}">{fill}</DataFill>'
        for n, (_, fill) in enumerate(slots)
        if fill is not None
    )
    return read_default_data_space(
        ET.fromstring(
            f'<RSRC><TM80><Section Index="0" IndexShift="{SHIFT}">{clients}'
            f"</Section></TM80><DFDS><Section>{fills}</Section></DFDS></RSRC>"
        )
    )


def _fill(xml: str) -> ET.Element:
    return ET.fromstring(f'<DataFill TypeID="2">{xml}</DataFill>')


@pytest.mark.parametrize(
    ("xml", "expected"),
    [
        ("<I8>-2</I8>", "fe"),
        ("<I16>-2</I16>", "fffe"),
        ("<I32>7</I32>", "00000007"),
        ("<I64>-1</I64>", "ffffffffffffffff"),
        ("<U8>200</U8>", "c8"),
        ("<U16>513</U16>", "0201"),
        ("<U32>6</U32>", "00000006"),
        ("<U64>5</U64>", "0000000000000005"),
        ("<SGL>1.5</SGL>", "3fc00000"),
        ("<DBL>48000000</DBL>", "4186e36000000000"),
        ("<EXT>1.00000000000000000000000000000000000000</EXT>", "3fff" + "00" * 14),
        ("<EXT>-1.5</EXT>", "bfff8" + "0" * 27),
        ("<EXT>0</EXT>", "00" * 16),
        ("<EXT>-0</EXT>", "80" + "00" * 15),
        ("<EXT>Infinity</EXT>", "7fff" + "00" * 14),
        ("<EXT>nan (0x7FFF8000000000000000000000000000)</EXT>", "7fff8" + "0" * 27),
        (
            "<EXT>1.68105157155604675313133890866087630130e-4932</EXT>",
            "0000" + "80" + "00" * 13,  # half the smallest normal: 2**-16383
        ),
        ("<Boolean>1</Boolean>", "01"),
        ("<Boolean>0</Boolean>", "00"),
        ("<String />", "00000000"),
        ("<String>ab</String>", "000000026162"),
        ("<String><![CDATA[a&#x00;b]]></String>", "00000003610062"),
        ("<EB>64</EB>", "40"),
        ("<EW>2</EW>", "0002"),
        ("<EL>1</EL>", "00000001"),
        ("<Array><dim>0</dim></Array>", "00000000"),
        ("<Array><dim>2</dim><I16>1</I16><I16>2</I16></Array>", "0000000200010002"),
        (
            # NI "Flattened Data": the size of each dimension, then the elements
            "<Array><dim>2</dim><dim>3</dim><U8>1</U8><U8>2</U8><U8>3</U8>"
            "<U8>4</U8><U8>5</U8><U8>6</U8></Array>",
            "00000002" "00000003" "010203040506",
        ),
        ("<Array><dim>0</dim><dim>2</dim></Array>", "00000000" "00000002"),
        ("<Cluster><U8>1</U8><String>x</String></Cluster>", "010000000178"),
        (
            "<SpecialDSTMCluster><Array><dim>0</dim></Array></SpecialDSTMCluster>",
            "00000000",
        ),
        ("<TypeDef><EW>1</EW></TypeDef>", "0001"),
        ('<Path Ident="PTH0" TpVal="0" />', "5054483000000004" "00000000"),
        (
            '<Path Ident="PTH0" TpVal="1"><String>a</String><String>bc</String></Path>',
            "5054483000000009" "00010002" "0161" "026263",
        ),
    ],
)
def test_a_data_fill_flattens_to_the_bytes_a_stored_value_has(
    xml: str, expected: str
) -> None:
    flat = flatten_data_fill(_fill(xml))
    assert flat.unsupported_tag is None
    assert flat.data is not None and flat.data.hex() == expected


@pytest.mark.parametrize(
    ("xml", "tag"),
    [
        ("<EXT>not a number</EXT>", "EXT"),
        ('<VisaRef StoredAs="String">COM1</VisaRef>', "VisaRef"),
        ("<UsrDefndTag>dev1</UsrDefndTag>", "UsrDefndTag"),
        ('<Path Ident="PTH0" TpVal="3" />', "Path"),
        ("<Array><U8>0</U8></Array>", "Array of no dimensions"),
        ("<Cluster><U8>1</U8><LVObjCtl>0</LVObjCtl></Cluster>", "LVObjCtl"),
        ("<RepeatedBlock><I32>0</I32></RepeatedBlock>", "RepeatedBlock"),
    ],
)
def test_a_tag_that_cannot_be_proven_is_reported_not_guessed(
    xml: str, tag: str
) -> None:
    flat = flatten_data_fill(_fill(xml))
    assert flat.data is None
    assert flat.unsupported_tag == tag


def test_a_string_is_encoded_with_the_encoding_of_the_vi() -> None:
    fill = _fill("<String>é</String>")
    assert flatten_data_fill(fill, "cp1252").data == b"\x00\x00\x00\x01\xe9"
    assert flatten_data_fill(fill, "cp932").unsupported_tag == "String"


@pytest.mark.parametrize(
    ("kind", "name", "width"),
    [
        (LVTypeKind.ENUM, "UnitUInt8", 1),
        (LVTypeKind.ENUM, "UnitUInt16", 2),
        (LVTypeKind.ENUM, "UnitUInt32", 4),
        (LVTypeKind.RING, "UnitUInt16", 2),
        (LVTypeKind.PRIMITIVE, "UnitUInt16", 2),
    ],
)
def test_the_default_of_an_enum_or_ring_is_zero_of_its_unsigned_width(
    kind: LVTypeKind, name: str, width: int
) -> None:
    assert type_default_bytes(LVType(kind=kind, underlying_type=name)) == bytes(width)


def test_the_default_of_a_type_is_zero_empty_or_a_cluster_of_those() -> None:
    assert type_default_bytes(scalar("NumInt32")) == bytes(4)
    assert type_default_bytes(scalar("NumUInt8")) == bytes(1)
    assert type_default_bytes(scalar("NumFloat64")) == bytes(8)
    assert type_default_bytes(scalar("Boolean")) == bytes(1)
    assert type_default_bytes(scalar("String")) == bytes(4)
    assert type_default_bytes(array("NumInt32")) == bytes(4)
    assert type_default_bytes(array("NumInt32", 2)) == bytes(8)
    assert type_default_bytes(scalar("Refnum")) == bytes(4)
    assert type_default_bytes(replace(scalar("Refnum"), classname="C.lvclass")) is None
    assert type_default_bytes(replace(scalar("Refnum"), ref_type="VisaRef")) is None
    assert type_default_bytes(scalar("Path")) == b"PTH0\x00\x00\x00\x04" + bytes(4)
    assert len(type_default_bytes(scalar("LVVariant")) or b"") == 20
    assert type_default_bytes(None) is None


def test_the_data_space_reads_the_shift_the_slots_and_the_fills() -> None:
    space = _space(("a", "<U32>6</U32>"), ("b", None), ("c", "<U8>1</U8>"))
    assert space.index_shift == SHIFT
    assert sorted(space.fills) == [SHIFT, SHIFT + 2]
    assert space.default_value_types == frozenset({SHIFT + 1})
    assert space.constant_value("0", None).value_hex == "00000006"
    assert space.constant_value("2", None).value_hex == "01"
    assert space.constant_value("1", None).gap is not None
    assert space.constant_value(None, None).gap is None
    empty = read_default_data_space(ET.fromstring("<RSRC />"))
    assert empty.constant_value("0", None) == (None, None)


def test_a_nan_keeps_the_bits_its_text_gives() -> None:
    nan = "nan (0x7FFFFFFFFFFFFFFF)"
    assert flatten_data_fill(_fill(f"<DBL>{nan}</DBL>")).data == bytes.fromhex(
        "7fffffffffffffff"
    )
    single = flatten_data_fill(_fill("<SGL>nan (0x7FC00000)</SGL>"))
    assert single.data == bytes.fromhex("7fc00000")
    assert flatten_data_fill(_fill("<DBL>-inf</DBL>")).data == bytes.fromhex(
        "fff0000000000000"
    )


@pytest.mark.parametrize(
    ("name", "width"),
    [
        ("NumFloat32", 4),
        ("NumFloat64", 8),
        ("NumFloatExt", 16),
        ("NumComplex64", 8),
        ("NumComplex128", 16),
        ("NumComplexExt", 32),
        ("UnitFloat32", 4),
        ("UnitFloat64", 8),
        ("UnitFloatExt", 16),
        ("UnitComplex64", 8),
        ("UnitComplex128", 16),
        ("UnitComplexExt", 32),
    ],
)
def test_the_default_of_every_float_is_its_flattened_width_of_zero_bytes(
    name: str, width: int
) -> None:
    assert name in FLOAT_TYPE_NAMES
    assert type_default_bytes(scalar(name)) == bytes(width)


def test_a_data_file_array_code_exists_only_for_single_and_double_reals() -> None:
    assert array_typecode(scalar("NumFloat32")) == ("f", False)
    assert array_typecode(scalar("NumFloat64")) == ("d", False)
    for name in FLOAT_TYPE_NAMES - {
        "NumFloat32",
        "NumFloat64",
        "UnitFloat32",
        "UnitFloat64",
    }:
        assert array_typecode(scalar(name)) is None, name
    assert array_typecode(scalar("UnitFloat32")) == ("f", False)
    assert array_typecode(scalar("UnitFloat64")) == ("d", False)


@pytest.mark.parametrize(
    ("name", "width"),
    [("NumFloatExt", 16), ("NumComplex128", 16), ("NumComplexExt", 32)],
)
def test_an_array_of_wide_floats_too_large_to_keep_has_its_extent_from_the_width(
    monkeypatch: pytest.MonkeyPatch, name: str, width: int
) -> None:
    # The elements are built by their flattened layout (an EXT is 16 bytes, a CDB
    # two 8-byte reals, a CXT two EXT); the keep limit is lowered so a short array
    # is "too large to keep" and its extent comes from ``_fixed_element_width``.
    assert _fixed_element_width(scalar(name)) == width
    monkeypatch.setattr(vi, "MAX_STORED_ARRAY_ELEMENTS", 2)
    elements = b"".join(bytes([n]) * width for n in range(1, 4))
    data = (3).to_bytes(4, "big") + elements + b"\xaa" * 7
    reads: list[LVType] = []
    read_element = vi._decode_element

    def counting(data: bytes, lv_type: LVType) -> object:
        reads.append(lv_type)
        return read_element(data, lv_type)

    monkeypatch.setattr(vi, "_decode_element", counting)
    text, consumed, held = vi._decode_element(data, array(name))
    assert len(reads) == 1  # the extent came from the width: no element was read
    assert consumed == 4 + 3 * width
    assert text == "<3 elements, values not kept>"
    assert isinstance(held, ValuesNotKept)
    assert (held.element_count, held.dimension_sizes) == (3, (3,))
    assert held.element_bytes == elements
