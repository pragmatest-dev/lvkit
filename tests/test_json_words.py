"""Every word the JSON of a VI writes is lvnet's word for that concept.

The JSON of the round-trip sample VIs is walked, and each word value (a ``kind``, a
``mode``, a ``direction``, an ``error_case``) is looked up in the table the lvnet
writer takes it from; a word that field has no table for fails the test.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from lvkit.graph.border_kind import (
    SEQUENCE_LOCAL_WORD,
    SHIFT_REGISTER_WORD,
    TUNNEL_WORD,
    BorderKind,
    ScopeTerminalSide,
    border_word,
)
from lvkit.graph.json_schema import type_words
from lvkit.graph.lvnet_case_values import ERROR_WORD, NO_ERROR_WORD
from lvkit.graph.lvnet_grammar import _LVNET_INSTANCE_KEYWORDS
from lvkit.graph.lvnet_unknown import UNKNOWN
from lvkit.graph.netlist import build_netlist_from_graph
from lvkit.graph.netlist_events import (
    PANE_WORD,
    THIS_APPLICATION_WORD,
    THIS_VI_WORD,
)
from lvkit.graph.netlist_json import netlist_to_dict
from lvkit.graph.netlist_models import (
    REFERENCE_TARGET_WORDS,
    CompoundMode,
    DependencyKind,
    TunnelModeSetting,
)
from lvkit.graph.structure_words import STRUCTURE_WORDS
from lvkit.path_value import PathType
from tests.test_lvnet_roundtrip import _ROUND_TRIP_CASES, _load

_NODE_WORDS = set(_LVNET_INSTANCE_KEYWORDS.values())
_ITEM_WORDS = (
    _NODE_WORDS
    | STRUCTURE_WORDS
    | {"constant", "feedback-node", "indicator-write", "control-read"}
)
_OUTPUT_WORDS = {TUNNEL_WORD, SHIFT_REGISTER_WORD, SEQUENCE_LOCAL_WORD}
_EVENT_SOURCE_WORDS = {
    "control",
    PANE_WORD,
    THIS_APPLICATION_WORD,
    THIS_VI_WORD,
    "registered",
    "unstored",
}
_ALLOWED: dict[str, set[str]] = {
    "item": _ITEM_WORDS,
    "settings": _NODE_WORDS | STRUCTURE_WORDS,
    "output": _OUTPUT_WORDS,
    "border": {border_word(kind) for kind in BorderKind},
    "structure_kind": set(STRUCTURE_WORDS),
    "direction": {side.value for side in ScopeTerminalSide},
    "type": set(type_words()),
    "default": {"value", "behavior", UNKNOWN},
    "dependency": {kind.lvnet_word for kind in DependencyKind},
    "event_source": _EVENT_SOURCE_WORDS,
    "path": {kind.name.lower() for kind in PathType},
    "reference": set(REFERENCE_TARGET_WORDS.values()),
    "tunnel_mode": {mode.value for mode in TunnelModeSetting},
    "compound_mode": {mode.value for mode in CompoundMode},
    "error_case": {NO_ERROR_WORD, ERROR_WORD},
}


def _words(node: Any, parent_key: str = "") -> Iterator[tuple[str, str]]:
    """``(table, word)`` for every word value under ``node``, which sits under
    ``parent_key``."""
    if isinstance(node, list):
        for item in node:
            yield from _words(item, parent_key)
        return
    if not isinstance(node, dict):
        return
    kind = node.get("kind")
    if isinstance(kind, str):
        yield _table_of(node, parent_key), kind
    for key in ("structure_kind", "error_case"):
        if key in node:
            yield key, node[key]
    if "direction" in node and "structure" in node:
        yield "direction", node["direction"]
    if "mode" in node and isinstance(node["mode"], str):
        yield "tunnel_mode" if "net" in node else "compound_mode", node["mode"]
    for key, value in node.items():
        yield from _words(value, key)


def _table_of(node: dict[str, Any], parent_key: str) -> str:
    if "structure" in node:
        return "border"
    if "components" in node:
        return "path"
    if parent_key == "body":
        return "item"
    if parent_key == "settings":
        return "settings"
    if parent_key == "outputs" and "net" in node:
        return "output"
    if parent_key == "dependencies":
        return "dependency"
    if parent_key == "reference":
        return "reference"
    if "type" in node:
        return "default"
    if parent_key == "source":
        return "event_source"
    return "type"


@pytest.mark.needs_samples
@pytest.mark.parametrize("vi_path", _ROUND_TRIP_CASES)
def test_every_word_the_json_writes_is_lvnets(vi_path: Path) -> None:
    loaded = _load(vi_path)
    if loaded is None:
        pytest.skip(f"sample corpus VI not present: {vi_path}")
    graph, vi_name = loaded
    module = build_netlist_from_graph(graph, vi_name)
    document = netlist_to_dict(module, verbose=True)
    strays = sorted(
        {
            (table, word)
            for table, word in _words(document)
            if word not in _ALLOWED[table]
        }
    )
    assert not strays


def test_a_border_word_is_the_word_of_the_terminal_line() -> None:
    assert {border_word(kind) for kind in BorderKind} == {
        "tunnel",
        "shift-register",
        "sequence-local",
        "i",
        "selector",
        "N",
        "P",
        "condition",
        "dynamic",
        "timeout",
    }


_VALUE_KEYS = ("value", "default", "element_default", "options")
_SNAKE_CASE = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*_?$|^[A-Z]$|^[0-9]+$")


def _keys(node: Any, user_text: bool = False) -> Iterator[str]:
    """Every key of ``node``'s objects, except the keys a user chose: the field
    names of a cluster value."""
    if isinstance(node, list):
        for item in node:
            yield from _keys(item, user_text)
    elif isinstance(node, dict):
        for key, value in node.items():
            if not user_text:
                yield key
            yield from _keys(value, user_text or key in _VALUE_KEYS)


@pytest.mark.needs_samples
@pytest.mark.parametrize("vi_path", _ROUND_TRIP_CASES)
def test_every_key_the_json_writes_is_snake_case(vi_path: Path) -> None:
    loaded = _load(vi_path)
    if loaded is None:
        pytest.skip(f"sample corpus VI not present: {vi_path}")
    graph, vi_name = loaded
    module = build_netlist_from_graph(graph, vi_name)
    document = netlist_to_dict(module, verbose=True)
    assert not sorted({k for k in _keys(document) if not _SNAKE_CASE.match(k)})
