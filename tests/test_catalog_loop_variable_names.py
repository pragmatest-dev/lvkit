"""A catalog template's loop variable never takes the name of the wire an input
of the node carries: where an input is read inside a comprehension, the loop
variable starts with an underscore (``_i``), which no LabVIEW label spells by
accident, unlike ``i`` or ``prefix``."""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

import lvkit
from tests.prim_vi import Pin, array_of, generate, scalar

_DATA = Path(lvkit.__file__).parent / "data"
_I32 = scalar("NumInt32")
_STR = scalar("String")
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
# How a template spells an input: ``in_3``, or ``{array_in}`` (parsed as ``ph_``).
_INPUT = re.compile(r"^(in_\d+|ph_\w+)$")


def _templates(node: object, in_code: bool = False) -> Iterator[str]:
    if isinstance(node, dict):
        for key, value in node.items():
            code = in_code or key.startswith("python_code") or "expression" in key
            yield from _templates(value, code)
    elif isinstance(node, list):
        for value in node:
            yield from _templates(value, in_code)
    elif in_code and isinstance(node, str) and " for " in node:
        yield node


def _clashing_names(template: str) -> set[str]:
    """The loop variables of ``template`` without a leading underscore that are in
    scope where an input is read."""
    python = re.sub(r"(?<!\{)\{(\w+)\}(?!\})", r"ph_\1", template)
    tree = ast.parse(python.replace("{{", "{").replace("}}", "}"))
    clashing: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, _COMPREHENSIONS):
            continue
        # The first iterable is evaluated outside the comprehension's scope.
        first = {id(n) for n in ast.walk(node.generators[0].iter)}
        names = [
            n for n in ast.walk(node) if isinstance(n, ast.Name) and id(n) not in first
        ]
        if any(_INPUT.match(n.id) for n in names):
            clashing |= {
                n.id
                for n in names
                if isinstance(n.ctx, ast.Store) and not n.id.startswith("_")
            }
    return clashing


def test_the_rule_finds_a_clash() -> None:
    assert _clashing_names("[x for x in {array} if x not in {items}]") == {"x"}
    assert _clashing_names("[_x for _x in {array} if _x not in {items}]") == set()
    assert _clashing_names("[s.upper() for s in in_1]") == set()


def test_no_template_loop_variable_can_take_an_inputs_name() -> None:
    checked = 0
    clashes: list[str] = []
    for path in sorted(_DATA.rglob("*.json")):
        for template in _templates(json.loads(path.read_text(encoding="utf-8"))):
            checked += 1
            if names := _clashing_names(template):
                clashes.append(f"{path.name}: {sorted(names)} in {template}")
    assert checked > 100
    assert clashes == []


@pytest.mark.parametrize("wire", ["element", "i"])
def test_search_1d_array_finds_an_element_whatever_its_wire_is_named(
    wire: str,
) -> None:
    _, fn = generate(
        1901,
        "Search 1D Array",
        [
            Pin(3, "input", array_of(_I32), source="data"),
            Pin(2, "input", _I32, source=wire),
            Pin(1, "input", _I32),
            Pin(0, "output", _I32, sink="found"),
        ],
        {"data": array_of(_I32), wire: _I32},
        {"found": _I32},
    )
    assert fn([7, 8, 9], 9).found == 2


@pytest.mark.parametrize("wire", ["text", "prefix", "i"])
def test_match_first_string_matches_whatever_its_wire_is_named(wire: str) -> None:
    _, fn = generate(
        1532,
        "Match First String",
        [
            Pin(2, "input", array_of(_STR), source="prefixes"),
            Pin(3, "input", _STR, source=wire),
            Pin(0, "output", _I32, sink="found"),
            Pin(1, "output", _STR, sink="rest"),
        ],
        {"prefixes": array_of(_STR), wire: _STR},
        {"found": _I32, "rest": _STR},
    )
    result = fn(["CH", "MATH"], "MATH1")
    assert (result.found, result.rest) == (1, "1")
