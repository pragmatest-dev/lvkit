"""The type string (a type descriptor as 16-bit integers): the exact words NI's
"Type Descriptors" page gives, and the round trip through ``decode``."""

from __future__ import annotations

import pytest

from lvkit.models import ClusterField, EnumValue, LVType, LVTypeKind
from lvkit.type_string import TypeStringError, decode, encode
from tests.corpus_graphs import load_corpus_vi
from tests.native_vi import array, scalar
from tests.samples import SAMPLES_ROOT

I16 = scalar("NumInt16")
U32 = scalar("NumUInt32")
I32 = scalar("NumInt32")
DBL = scalar("NumFloat64")
BOOL = scalar("Boolean")
STR = scalar("String")


def words(*hex_words: int) -> list[int]:
    return [w - 0x10000 if w & 0x8000 else w for w in hex_words]


def cluster(*members: LVType) -> LVType:
    return LVType(
        kind=LVTypeKind.CLUSTER,
        fields=[
            ClusterField(name=f"m{i}", type=t, labelled=False)
            for i, t in enumerate(members)
        ],
    )


def enum(*labels: str) -> LVType:
    return LVType(
        kind=LVTypeKind.ENUM,
        underlying_type="UnitUInt8",
        values={label: EnumValue(value=i) for i, label in enumerate(labels)},
    )


def test_a_number_is_a_four_byte_descriptor() -> None:
    assert encode(I32) == words(0x0004, 0x0003)
    assert encode(DBL) == words(0x0004, 0x000A)
    assert encode(BOOL) == words(0x0004, 0x0021)


def test_a_string_is_variable_sized() -> None:
    assert encode(STR) == words(0x0008, 0x0030, 0xFFFF, 0xFFFF)


def test_arrays_hold_their_element_inline() -> None:
    assert encode(array("NumFloat64")) == words(
        0x000E, 0x0040, 0x0001, 0xFFFF, 0xFFFF, 0x0004, 0x000A
    )
    assert encode(array("Boolean", 2)) == words(
        0x0012, 0x0040, 0x0002, 0xFFFF, 0xFFFF, 0xFFFF, 0xFFFF, 0x0004, 0x0021
    )


def test_a_cluster_holds_its_members_inline() -> None:
    assert encode(cluster(I16, U32)) == words(
        0x000E, 0x0050, 0x0002, 0x0004, 0x0002, 0x0004, 0x0007
    )


def test_an_enum_lists_its_items() -> None:
    expected = words(
        0x0016, 0x0015, 0x0003, 0x0261, 0x6D02, 0x666D, 0x0966, 0x6D20,
        0x7374, 0x6572, 0x656F,
    )  # fmt: skip
    assert encode(enum("am", "fm", "fm stereo")) == expected


@pytest.mark.parametrize(
    "lv_type",
    [
        I32,
        DBL,
        BOOL,
        STR,
        array("NumInt32"),
        array("Boolean", 2),
        cluster(STR, I16),
        cluster(array("NumInt16"), cluster(DBL, BOOL)),
        array(cluster(STR, I16)),
    ],
)
def test_decode_reads_back_what_encode_wrote(lv_type: LVType) -> None:
    decoded = decode(encode(lv_type))
    assert encode(decoded) == encode(lv_type)
    assert decoded.kind == lv_type.kind
    assert decoded.underlying_type in (lv_type.underlying_type, "Cluster", "Array")


def test_decode_reads_a_cluster_of_a_string_and_an_i16() -> None:
    decoded = decode(encode(cluster(STR, I16)))
    assert decoded.kind == LVTypeKind.CLUSTER
    assert [f.type.underlying_type for f in decoded.fields or []] == [
        "String",
        "NumInt16",
    ]


def test_decode_reads_the_enum_items() -> None:
    decoded = decode(encode(enum("am", "fm", "fm stereo")))
    assert decoded.kind == LVTypeKind.ENUM
    assert list(decoded.values or {}) == ["am", "fm", "fm stereo"]


def test_a_named_descriptor_is_read() -> None:
    # NI's example: an I16 named "radio" (size 4 + 6, flag 0x40 on the code word).
    assert decode(words(0x000A, 0x4002, 0x0572, 0x6164, 0x696F)).underlying_type == (
        "NumInt16"
    )


@pytest.mark.parametrize(
    "numbers",
    [
        [],
        words(0x0004),
        words(0x0008, 0x0003),
        words(0x0004, 0x0003, 0x0004, 0x0003),
        words(0x0004, 0x00FE),
    ],
)
def test_decode_refuses_what_is_not_a_descriptor(numbers: list[int]) -> None:
    with pytest.raises(TypeStringError):
        decode(numbers)


def test_a_type_with_no_layout_has_no_type_string() -> None:
    with pytest.raises(TypeStringError):
        encode(scalar("Path"))
    with pytest.raises(TypeStringError):
        encode(array(array("NumInt8")))


def test_the_documented_named_i16_is_written() -> None:
    # NI's example: an I16 named "radio" (size 4 + 6, flag 0x40 on the code word).
    assert encode(I16, "radio") == words(0x000A, 0x4002, 0x0572, 0x6164, 0x696F)


def test_a_labelled_cluster_member_is_written_named_and_an_unlabelled_one_is_not() -> (
    None
):
    # Members "a" (I16) and "bc" (U32), then an unlabelled I16. A name is a Pascal
    # string padded to an even length ("bc" is 3 bytes, so 4), counted in the size.
    members = [
        ClusterField("a", I16),
        ClusterField("bc", U32),
        ClusterField("m2", I16, labelled=False),
    ]
    named = LVType(kind=LVTypeKind.CLUSTER, fields=members)
    assert encode(named) == words(
        0x0018, 0x0050, 0x0003,
        0x0006, 0x4002, 0x0161,
        0x0008, 0x4007, 0x0262, 0x6300,
        0x0004, 0x0002,
    )  # fmt: skip


TIMESTAMP = LVType(
    LVTypeKind.PRIMITIVE, underlying_type="MeasureData", measure_flavor="TimeStamp"
)


def test_a_time_stamp_is_the_pages_descriptor_with_its_cluster_of_four_integers() -> (
    None
):
    # NI's "Type Descriptors": size 001C, waveform-family code 0054, subtype 0006,
    # then the cluster of four 32-bit integers (22 bytes: 6 + 4 x 4).
    assert encode(TIMESTAMP) == words(
        0x001C,
        0x0054,
        0x0006,
        0x0016,
        0x0050,
        0x0004,
        0x0004,
        0x0003,
        0x0004,
        0x0003,
        0x0004,
        0x0007,
        0x0004,
        0x0007,
    )


def test_a_named_time_stamp_ends_in_its_name() -> None:
    plain = encode(TIMESTAMP)
    named = encode(TIMESTAMP, "when")
    assert named[0] == plain[0] + 6
    assert named[1] == 0x4054
    assert named[2:-3] == plain[2:]
    assert named[-3:] == words(0x0477, 0x6865, 0x6E00)
    decoded = decode(named)
    assert decoded.is_timestamp
    assert encode(decoded, "when") == named


@pytest.mark.parametrize("lv_type", [TIMESTAMP, cluster(TIMESTAMP, I32)])
def test_decode_reads_back_a_time_stamp(lv_type: LVType) -> None:
    decoded = decode(encode(lv_type))
    assert encode(decoded) == encode(lv_type)


def test_a_waveform_family_descriptor_that_is_not_a_time_stamp_is_refused() -> None:
    # A digital data descriptor (subtype 7) has no layout here.
    with pytest.raises(TypeStringError):
        decode(words(0x0006, 0x0054, 0x0007))
    with pytest.raises(TypeStringError):
        encode(
            LVType(
                LVTypeKind.PRIMITIVE,
                underlying_type="MeasureData",
                measure_flavor="Digitaldata",
            )
        )


def test_names_round_trip_through_decode() -> None:
    original = LVType(
        kind=LVTypeKind.CLUSTER,
        fields=[
            ClusterField("count", I32),
            ClusterField("text", STR),
            ClusterField("flag", BOOL),
            ClusterField("m3", array("NumFloat64"), labelled=False),
        ],
    )
    decoded = decode(encode(original))
    assert [(f.name, f.labelled) for f in decoded.fields or []][:3] == [
        ("count", True),
        ("text", True),
        ("flag", True),
    ]
    assert (decoded.fields or [])[3].labelled is False
    assert encode(decoded) == encode(original)


def class_type(qualified: str) -> LVType:
    return LVType(
        kind=LVTypeKind.PRIMITIVE,
        underlying_type="Refnum",
        ref_type="UDClassInst",
        classname=qualified,
        class_file=qualified.split(":")[-1],
    )


# A class refnum as the VI file stores it (kind 30, field 0, the length of the name
# parts, each part behind its length, a zero length, no pad byte for 19):
# ``TestSuite.lvclass`` in JKI VI Tester's Set Front Panel TestSuite Object Control
# Value.vi.
TEST_SUITE_WORDS = words(
    0x001C, 0x0070, 0x001E, 0x0000, 0x1311, 0x5465, 0x7374, 0x5375, 0x6974,
    0x652E, 0x6C76, 0x636C, 0x6173, 0x7300,
)  # fmt: skip


def test_a_class_is_the_descriptor_a_vi_file_stores_for_its_refnum() -> None:
    assert encode(class_type("TestSuite.lvclass")) == TEST_SUITE_WORDS


def test_decode_reads_a_class_back() -> None:
    decoded = decode(TEST_SUITE_WORDS)
    assert decoded.ref_type == "UDClassInst"
    assert decoded.classname == "TestSuite.lvclass"
    assert decoded.class_file == "TestSuite.lvclass"


@pytest.mark.parametrize(
    "qualified",
    [
        "TestSuite.lvclass",
        "Lib.lvlib:Thing.lvclass",
        "Outer.lvlib:Inner.lvlib:Deep.lvclass",
        "A.lvclass",
    ],
)
def test_a_class_round_trips_with_its_qualified_name(qualified: str) -> None:
    original = class_type(qualified)
    decoded = decode(encode(original))
    assert decoded.classname == qualified
    assert encode(decoded) == encode(original)
    named = encode(original, "reference in")
    assert named[1] == 0x4070
    assert encode(decode(named), "reference in") == named


def test_a_class_member_of_a_cluster_round_trips() -> None:
    original = cluster(class_type("Lib.lvlib:Thing.lvclass"), I32)
    decoded = decode(encode(original))
    assert (decoded.fields or [])[0].type.classname == "Lib.lvlib:Thing.lvclass"
    assert encode(decoded) == encode(original)


def test_a_refnum_that_is_not_a_class_has_no_type_string() -> None:
    queue = LVType(
        kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum", ref_type="Queue"
    )
    with pytest.raises(TypeStringError):
        encode(queue)
    with pytest.raises(TypeStringError):
        encode(
            LVType(
                kind=LVTypeKind.PRIMITIVE,
                underlying_type="Refnum",
                ref_type="UDClassInst",
            )
        )


@pytest.mark.needs_samples
def test_the_class_constant_of_a_corpus_vi_has_the_stored_descriptor() -> None:
    path = SAMPLES_ROOT.joinpath(
        "JKI-VI-Tester/source/Utilities/"
        "Set Front Panel TestSuite Object Control Value.vi"
    )
    graph, key = load_corpus_vi(path.resolve())
    classes = [
        terminal.lv_type
        for node in graph.iter_nodes(key)
        for terminal in getattr(node, "terminals", [])
        if terminal.lv_type is not None
        and terminal.lv_type.ref_type == "UDClassInst"
        and terminal.lv_type.classname == "TestSuite.lvclass"
    ]
    assert classes
    assert encode(classes[0]) == TEST_SUITE_WORDS
    assert decode(TEST_SUITE_WORDS).classname == classes[0].classname
