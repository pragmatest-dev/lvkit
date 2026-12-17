"""Match First String (primitive 1532), per NI's docs: the first prefix in
string array that begins string gives index and output string (string with the
prefix removed); no match gives -1 and string unchanged; an empty prefix
matches."""

from __future__ import annotations

import pytest

from lvkit.primitive_resolver import get_resolver
from tests.prim_vi import Pin, array_of, generate, scalar

_STR = scalar("String")


def _match_first_string():
    pins = [
        Pin(2, "input", array_of(_STR), source="string_array"),
        Pin(3, "input", _STR, source="string"),
        Pin(0, "output", scalar("NumInt32"), sink="index"),
        Pin(1, "output", _STR, sink="output_string"),
    ]
    return generate(
        1532,
        "Match First String",
        pins,
        {"string_array": array_of(_STR), "string": _STR},
        {"index": scalar("NumInt32"), "output_string": _STR},
    )


def _run(string_array: list[str], string: str) -> tuple[int, str]:
    source, fn = _match_first_string()
    assert "lvkit" not in source
    result = fn(string_array, string)
    return result.index, result.output_string


@pytest.mark.parametrize(
    "string_array,string,expected",
    [
        (["CH", "MATH", "REF"], "CH1", (0, "1")),
        (["CH", "MATH", "REF"], "MATH1", (1, "1")),
        (["CH", "MATH", "REF"], "REF1", (2, "1")),
        (["CH", "MATH", "REF"], "XY1", (-1, "XY1")),
        (["AB", "A"], "ABC", (0, "C")),  # the first match wins, not the longest
        (["X", "", "A"], "ABC", (1, "ABC")),  # an empty prefix matches
        ([], "ABC", (-1, "ABC")),
        (["A"], "", (-1, "")),
    ],
)
def test_match_first_string(
    string_array: list[str], string: str, expected: tuple[int, str]
) -> None:
    assert _run(string_array, string) == expected


def test_match_first_string_identity() -> None:
    resolved = get_resolver().resolve(prim_id=1532)
    assert resolved.name == "Match First String"
    assert [(t.index, t.direction, t.name) for t in resolved.terminals] == [
        (0, "output", "index"),
        (1, "output", "output string"),
        (2, "input", "string array"),
        (3, "input", "string"),
    ]
