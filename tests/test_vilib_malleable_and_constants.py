"""Malleable vi.lib VIs (``.vim``) and Default Data Directory.

Indices are the ones corpus callers wire: Validate Get Connections Outputs.vi
wires Set Difference at 11 (requested pins, set 1) and 10 (pins found, set 2) in,
3 out; Is Site in Map.vi wires Search Unsorted 1D Array at 11 (array), 10
(element), 9 (start index, default 0), 6 (equals function) in, 2 out; Read Data
From LabVIEW INI.vi wires Enum to Array of Enums at 1 in, 0 out;
DefaultIconGlyphData.vi wires Dflt Data Dir.vi at 0 out.
"""

from __future__ import annotations

from enum import IntEnum
from pathlib import Path

import pytest

from lvkit.vilib_resolver import get_resolver
from tests.vilib_call import generate_call


class Animal(IntEnum):
    CAT = 0
    DOG = 1
    BIRD = 2


def test_malleable_vi_names_resolve_to_the_catalog() -> None:
    resolver = get_resolver()
    for name in (
        "Set Difference",
        "Search Unsorted 1D Array",
        "Enum to Array of Enums",
    ):
        assert resolver.resolve_by_name(f"{name}.vim") is resolver.resolve_by_name(
            f"{name}.vi"
        )
        assert resolver.resolve_by_name(f"{name}.vim") is not None


def test_set_difference() -> None:
    call = generate_call(
        "Set Difference.vim",
        {11: ("requested", "Set"), 10: ("found", "Set")},
        {3: ("missing", "Set")},
    )
    assert call.function({"a", "b", "c"}, {"b"}).missing == {"a", "c"}
    assert call.function({"a"}, {"a", "b"}).missing == set()


def test_search_unsorted_1d_array() -> None:
    call = generate_call(
        "Search Unsorted 1D Array.vim",
        {11: ("array", "Array"), 10: ("element", "NumInt32")},
        {2: ("index", "NumInt32")},
    )
    assert call.function([4, 7, 9, 7], 7).index == 1
    assert call.function([4, 7, 9], 5).index == -1
    assert call.function([], 5).index == -1


def test_search_unsorted_1d_array_start_index_and_equals_function() -> None:
    call = generate_call(
        "Search Unsorted 1D Array.vim",
        {
            11: ("array", "Array"),
            10: ("element", "NumInt32"),
            9: ("start", "NumInt32"),
            6: ("equals", "VIRefnum"),
        },
        {2: ("index", "NumInt32")},
    )
    assert call.function([7, 4, 7], 7, 1, None).index == 2
    assert call.function([7, 4, 7], 7, -3, None).index == 0
    assert call.function([7, 4, 7], 7, 3, None).index == -1
    assert call.function([1, 2, 3], 6, 0, lambda a, b: a * 2 == b).index == 2


def test_enum_to_array_of_enums() -> None:
    call = generate_call(
        "Enum to Array of Enums.vim",
        {1: ("enum", "NumUInt16")},
        {0: ("members", "Array")},
    )
    assert call.function(Animal.DOG).members == [Animal.CAT, Animal.DOG, Animal.BIRD]


def test_default_data_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    call = generate_call("Dflt Data Dir.vi", {}, {0: ("directory", "Path")})
    assert call.function().directory == tmp_path / "Documents" / "LabVIEW Data"
