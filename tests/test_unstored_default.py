"""A control that saves no value holds the default object of its class, or the empty
Picture; any other type's unrecorded default stays unrecorded (spec §4.1)."""

from __future__ import annotations

import pytest

from lvkit.graph.type_default_value import (
    default_structured_value,
    holds_default_value,
    unstored_default,
)
from lvkit.models import TIMESTAMP_FLAVOR, ClusterField, LVType, LVTypeKind

_CLASS = LVType(
    kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum", classname="TestCase.lvclass"
)
_PICTURE = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Picture")
_I32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")


def test_a_class_value_with_nothing_saved_is_its_default_object() -> None:
    assert unstored_default(_CLASS) == "TestCase.lvclass"
    assert holds_default_value("TestCase.lvclass", _CLASS)


def test_a_picture_with_nothing_saved_is_the_empty_picture() -> None:
    assert unstored_default(_PICTURE) == default_structured_value(_PICTURE)


def test_a_cluster_holding_a_reference_with_nothing_saved_is_its_default() -> None:
    """A reference is never saved, so a cluster of one has its default."""
    queue = LVType(
        kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum", ref_type="Queue"
    )
    cluster = LVType(
        kind=LVTypeKind.CLUSTER,
        fields=[ClusterField(name="q", type=queue), ClusterField(name="n", type=_I32)],
    )
    assert unstored_default(cluster) == default_structured_value(cluster)
    assert unstored_default(cluster) is not None


@pytest.mark.parametrize("lv_type", [_I32, None])
def test_any_other_type_has_no_unstored_default(lv_type: LVType | None) -> None:
    assert unstored_default(lv_type) is None


def test_an_input_whose_type_fixes_its_default() -> None:
    from lvkit.graph.type_default_value import fixed_default
    from lvkit.parser.data_fill import type_default_bytes
    from lvkit.parser.refnum_value import NULL_REFNUM
    handle_refnum = LVType(
        kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum", ref_type="Queue"
    )
    tag_refnum = LVType(
        kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum", ref_type="UsrDefndTag"
    )
    assert fixed_default(handle_refnum) == NULL_REFNUM
    assert fixed_default(tag_refnum) is None  # a tag refnum is saved as its name
    assert fixed_default(_CLASS) is None
    assert fixed_default(_I32) is None
    timestamp = LVType(
        kind=LVTypeKind.PRIMITIVE,
        underlying_type="MeasureData",
        measure_flavor=TIMESTAMP_FLAVOR,
    )
    assert type_default_bytes(timestamp) == bytes(16)
