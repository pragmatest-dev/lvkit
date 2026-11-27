"""A Variant To Data whose ``type`` is saved as a Variant (a malleable VI's data
type input) converts at run time to the shape of the value that arrives at
``type`` (``to_type_of`` of the generated ``variants`` module). Tiny handmade
diagrams, generated and executed."""

from __future__ import annotations

from collections import namedtuple
from dataclasses import dataclass

import pytest

from tests.helpers import error_cluster_type, generated_variants
from tests.native_vi import generate, node, scalar

VARIANT_TO_DATA = 8003
VARIANT = scalar("Variant")
INCOMPATIBLE = (
    "The data type of the variant is not compatible with the data type wired "
    "to the type input."
)


def _to_type_of():
    """A VI whose Variant To Data reads variant ``v`` and the type of ``t`` (both
    Variant controls; the data type is saved as a Variant); output ``d``."""
    terminals = [
        (0, "input", error_cluster_type()),
        (3, "output", error_cluster_type()),
        (8, "input", VARIANT),
        (9, "input", VARIANT),
        (11, "output", VARIANT),
    ]
    return generate(
        {"v": VARIANT, "t": VARIANT},
        {"d": VARIANT, "error_out": error_cluster_type()},
        [node("vd", VARIANT_TO_DATA, terminals)],
        [
            ("fp:v", "vd:8"),
            ("fp:t", "vd:9"),
            ("vd:11", "fp:d"),
            ("vd:3", "fp:error_out"),
        ],
    )


def _v(value: object, code: int = 0):
    variants = generated_variants()
    return variants.Variant(value, variants.LVType(code, "held"))


# Type-descriptor codes the converter reads by: a 32-bit integer, a double, a
# string, a Boolean, an array, a cluster.
I32_CODE, DBL_CODE, STRING_CODE, BOOLEAN_CODE, ARRAY_CODE, CLUSTER_CODE = (
    3,
    10,
    48,
    33,
    64,
    80,
)


def test_a_variant_sample_gives_the_variant_as_it_is() -> None:
    run = _to_type_of()
    given = _v(7, I32_CODE)
    result = run.function(given, generated_variants().Variant())
    assert result.d is given
    assert result.error_out is None


def test_a_cluster_of_nested_variants_converts_to_the_plain_cluster() -> None:
    run = _to_type_of()
    held = _v(
        [_v([_v("a", STRING_CODE), _v(2.5, DBL_CODE)], CLUSTER_CODE), _v(3, I32_CODE)],
        CLUSTER_CODE,
    )
    result = run.function(held, (("", 0.0), 0))
    assert result.error_out is None
    assert result.d == (("a", 2.5), 3)


def test_a_cluster_member_array_and_numbers_take_the_samples_shape() -> None:
    run = _to_type_of()
    held = _v(
        [_v([_v(1, I32_CODE), _v(2, I32_CODE)], ARRAY_CODE), _v(2.5, DBL_CODE)],
        CLUSTER_CODE,
    )
    result = run.function(held, ([0], 0))
    assert result.error_out is None
    assert result.d == ([1, 2], 2)  # a number into an integer rounds ties to even


def test_a_named_tuple_and_a_dataclass_sample_keep_their_form() -> None:
    run = _to_type_of()
    pair = namedtuple("pair", "name count")

    @dataclass
    class Item:
        name: str
        count: int

    held = _v([_v("x", STRING_CODE), _v(4, I32_CODE)], CLUSTER_CODE)
    assert run.function(held, pair("", 0)).d == pair("x", 4)
    assert run.function(held, Item("", 0)).d == Item("x", 4)


def test_an_array_of_clusters_converts_each_element_by_the_sample() -> None:
    run = _to_type_of()
    element = lambda n, s: _v(  # noqa: E731
        [_v(n, I32_CODE), _v(s, STRING_CODE)], CLUSTER_CODE
    )
    held = _v([element(1, "a"), element(2, "b")], ARRAY_CODE)
    result = run.function(held, [(0, "")])
    assert result.error_out is None
    assert result.d == [(1, "a"), (2, "b")]
    # An empty sample array leaves the elements as they are.
    assert run.function(_v([1, 2], ARRAY_CODE), []).d == [1, 2]


def test_a_value_that_does_not_fit_is_error_91() -> None:
    run = _to_type_of()
    for held, sample in (
        (_v("x", STRING_CODE), 0),  # a string is not a number
        (_v(True, BOOLEAN_CODE), 0),  # a Boolean is not a number
        (_v(3, I32_CODE), ""),
        (_v([_v(1, I32_CODE)], CLUSTER_CODE), (0, 0)),  # a member too few
        (generated_variants().Variant(), 0),  # an empty variant
        (_v(3, I32_CODE), (0,)),
    ):
        error = run.function(held, sample).error_out
        assert (error.code, error.status, error.source) == (
            91,
            True,
            "Variant To Data",
        )
        assert error.message == INCOMPATIBLE


def test_a_number_sample_rounds_ties_to_even_and_a_float_sample_floats() -> None:
    run = _to_type_of()
    assert run.function(_v(2.5, DBL_CODE), 0).d == 2
    assert run.function(_v(3, I32_CODE), 0.0).d == 3.0
    assert isinstance(run.function(_v(3, I32_CODE), 0.0).d, float)


@pytest.mark.parametrize("wired", [False])
def test_with_nothing_wired_to_type_the_variant_is_the_data(wired: bool) -> None:
    terminals = [
        (0, "input", error_cluster_type()),
        (3, "output", error_cluster_type()),
        (8, "input", VARIANT),
        (9, "input", VARIANT),
        (11, "output", VARIANT),
    ]
    run = generate(
        {"v": VARIANT},
        {"d": VARIANT},
        [node("vd", VARIANT_TO_DATA, terminals)],
        [("fp:v", "vd:8"), ("vd:11", "fp:d")],
    )
    given = _v(1, I32_CODE)
    assert run.function(given).d is given
