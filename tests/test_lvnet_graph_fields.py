"""Every field of the graph-side classes has a rule in ``lvnet_graph_fields``."""

from __future__ import annotations

import dataclasses
import inspect
import re
import typing
from pathlib import Path

from lvkit import models as m
from lvkit.graph import models as gm
from lvkit.graph import netlist_models as nm
from lvkit.graph.netlist_compare import FieldKind

from .lvnet_graph_fields import (
    GRAPH_DATA_ROOTS,
    GRAPH_FIELDS,
    NOT_GRAPH_DATA,
)

_MODULES = (gm, m)
_SPEC = (
    Path(__file__).resolve().parents[1] / "docs/_internal/design/netlist-language.md"
)


def _is_data_class(cls: type) -> bool:
    return hasattr(cls, "model_fields") or dataclasses.is_dataclass(cls)


def _declared_classes() -> set[type]:
    return {
        cls
        for mod in _MODULES
        for _, cls in inspect.getmembers(mod, inspect.isclass)
        if cls.__module__ == mod.__name__ and _is_data_class(cls)
    }


def _field_names(cls: type) -> list[str]:
    if hasattr(cls, "model_fields"):
        return list(cls.model_fields)
    return [f.name for f in dataclasses.fields(cls)]


def _declared_fields(cls: type) -> list[str]:
    """The fields ``cls`` declares: those no base class has."""
    inherited: set[str] = set()
    for base in cls.__mro__[1:]:
        if _is_data_class(base):
            inherited |= set(_field_names(base))
    return [name for name in _field_names(cls) if name not in inherited]


def _classes_in(tp: object, found: set[type]) -> None:
    if inspect.isclass(tp):
        found.add(tp)
    for arg in typing.get_args(tp):
        _classes_in(arg, found)


def _graph_data_classes() -> set[type]:
    """The classes a graph node or ``VIContext`` holds, from their annotations,
    plus ``GRAPH_DATA_ROOTS``."""
    namespace = {**vars(gm), **vars(m)}
    names = {mod.__name__ for mod in _MODULES}
    roots = [
        cls
        for _, cls in inspect.getmembers(gm, inspect.isclass)
        if issubclass(cls, gm.GraphNode)
    ]
    stack = [*roots, gm.VIContext, *GRAPH_DATA_ROOTS]
    seen: set[type] = set()
    while stack:
        cls = stack.pop()
        if cls in seen or cls.__module__ not in names:
            continue
        seen.add(cls)
        stack.extend(base for base in cls.__mro__ if base.__module__ in names)
        for annotation in typing.get_type_hints(cls, globalns=namespace).values():
            found: set[type] = set()
            _classes_in(annotation, found)
            stack.extend(found)
    return {cls for cls in seen if _is_data_class(cls)}


def _label(key: tuple[type, str]) -> str:
    return f"{key[0].__name__}.{key[1]}"


def test_every_class_is_graph_data_or_listed_with_a_reason() -> None:
    in_scope = _graph_data_classes()
    listed = set(NOT_GRAPH_DATA)
    overlap = sorted(c.__name__ for c in in_scope & listed)
    assert not overlap, f"in NOT_GRAPH_DATA but held by the graph: {overlap}"
    unplaced = sorted(c.__name__ for c in _declared_classes() - in_scope - listed)
    assert not unplaced, (
        f"neither reached from the graph nor in NOT_GRAPH_DATA: {unplaced}"
    )
    stale = sorted(c.__name__ for c in listed - _declared_classes())
    assert not stale, f"NOT_GRAPH_DATA names a class that no longer exists: {stale}"


def test_every_graph_field_has_a_rule() -> None:
    declared = {
        (cls, name) for cls in _graph_data_classes() for name in _declared_fields(cls)
    }
    missing = sorted(_label(k) for k in declared - set(GRAPH_FIELDS))
    extra = sorted(_label(k) for k in set(GRAPH_FIELDS) - declared)
    assert not missing and not extra, (
        f"fields with no rule: {missing}; "
        f"rules for a field that does not exist: {extra}"
    )


def _model_classes() -> dict[str, type]:
    return {
        name: cls
        for name, cls in inspect.getmembers(nm, inspect.isclass)
        if dataclasses.is_dataclass(cls)
    }


def test_carried_rows_name_a_model_field() -> None:
    model_classes = _model_classes()
    bad: list[str] = []
    for key, rule in GRAPH_FIELDS.items():
        if rule.kind is not FieldKind.CARRIED:
            assert rule.target is None, f"{_label(key)}: only CARRIED has a target"
            continue
        target = rule.target or ""
        class_name, _, field_name = target.partition(".")
        cls = model_classes.get(class_name)
        if cls is None or field_name not in {f.name for f in dataclasses.fields(cls)}:
            bad.append(f"{_label(key)} -> {target!r}")
        assert rule.where, f"{_label(key)}: CARRIED needs a file:line"
    assert not bad, f"CARRIED targets that are not NetlistModule-side fields: {bad}"


def _section_11_3_first_cells() -> list[str]:
    lines = _SPEC.read_text(encoding="utf-8").splitlines()
    start = next(i for i, t in enumerate(lines) if t.startswith("### 11.3"))
    end = next(i for i, t in enumerate(lines) if t.startswith("### 11.4"))
    cells = []
    for text in lines[start:end]:
        if not text.startswith("|") or set(text) <= set("|- "):
            continue
        cell = text.split("|")[1].strip().replace("`", "")
        if cell != "Fact":
            cells.append(cell)
    return cells


def test_not_carried_rows_cite_section_11_3() -> None:
    cells = _section_11_3_first_cells()
    assert len(cells) >= 10, f"read too few rows of §11.3: {cells}"
    bad = []
    for key, rule in GRAPH_FIELDS.items():
        if rule.kind is not FieldKind.NOT_CARRIED:
            continue
        note = rule.note.replace("`", "")
        if not any(cell[:30] in note for cell in cells):
            bad.append(_label(key))
    assert not bad, f"NOT_CARRIED rows that quote no §11.3 row: {bad}"


def test_known_loss_rows_name_a_section_18_bullet_or_say_not_in_18() -> None:
    pattern = re.compile(r"\[(§18 bullet '.+'|not in §18)\]$")
    bad = [
        _label(key)
        for key, rule in GRAPH_FIELDS.items()
        if rule.kind is FieldKind.KNOWN_LOSS and not pattern.search(rule.note)
    ]
    assert not bad, f"KNOWN_LOSS rows with no §18 reference: {bad}"
