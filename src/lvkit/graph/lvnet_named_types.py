"""Which types the ``types:`` section names, and how it is written (spec §10.2).

A NAMED type is one that carries a typedef identity (``LVType.typedef_name``): it
is written ``TypeDef{'<identity>'}`` wherever it stands and defined once in
``types:``, as ``type '<identity>' : <definition>``. A class is identified by its
``classname`` and has no entry. Verbose lists every named type reachable from any
type the document writes, sorted by identity; terse lists the ones its own lines
write (it leaves out the connector panes of ``uses:``).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from ..models import LVType, LVTypeKind, _is_canonical_error_cluster
from ..string_literal import quote_name
from .construction import wire_view
from .lvnet_grammar import (
    _LVNET_INDENT,
    _LVNET_TYPE_SEP,
    _TYPES_HEADER_LINE,
)
from .lvnet_repeated_types import Naming
from .lvnet_type_write import Expansion, definition_text
from .netlist_compare import types_equal
from .netlist_models import (
    NetlistConstant,
    NetlistInstance,
    NetlistItem,
    NetlistModule,
    NetlistScope,
)

_TYPE_ENTRY_WORD = "type"
_ENTRY_INDENT = _LVNET_INDENT * 2


def named_identity(lv_type: LVType) -> str | None:
    """The typedef identity of ``lv_type``, None for a type that has none."""
    return lv_type.typedef_name or None


def _member_types(lv_type: LVType) -> Iterator[LVType]:
    """The types ``lv_type``'s text writes inside itself."""
    if lv_type.unreadable is not None or lv_type.dotnet_type is not None:
        return
    if lv_type.kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF):
        if not _is_canonical_error_cluster(lv_type):
            for f in lv_type.fields or ():
                if f.type is not None:
                    yield f.type
        return
    if lv_type.element_type is not None:
        yield lv_type.element_type
    for slot in lv_type.pane or ():
        yield slot.type
    if lv_type.value_type is not None:
        yield lv_type.value_type
    for row in lv_type.event_rows or ():
        if row.type is not None:
            yield row.type


def iter_named_subtypes(
    lv_type: LVType, _visited: set[int] | None = None
) -> Iterator[tuple[str, LVType]]:
    """Every NAMED type reachable from ``lv_type`` -- itself (if named) plus
    every named type nested inside it, whether or not ``lv_type`` is named. An
    error cluster is opaque (``Error``) and a .NET type is one name, so nothing
    is descended into there. ``_visited`` (by ``id()``) guards a self-referential
    ``LVType`` graph."""
    if _visited is None:
        _visited = set()
    if id(lv_type) in _visited:
        return
    _visited.add(id(lv_type))
    identity = named_identity(lv_type)
    if identity is not None:
        yield identity, lv_type
    for member in _member_types(lv_type):
        yield from iter_named_subtypes(member, _visited)


def _body_types(items: list[NetlistItem]) -> Iterator[LVType]:
    """Every type a body item's lines write: an instance's terminals, a constant,
    and what a structure's header, registers and tunnels declare."""
    for item in items:
        if isinstance(item, NetlistInstance):
            for b in item.inputs:
                if b.lv_type is not None:
                    yield b.lv_type
            for o in item.outputs:
                if o.lv_type is not None:
                    yield o.lv_type
        elif isinstance(item, NetlistConstant):
            if item.lv_type is not None:
                yield item.lv_type
        elif isinstance(item, NetlistScope):
            for frame in item.frames:
                yield from _body_types(frame.body)
            for terminal in item.terminals:
                if terminal.declared.lv_type is not None:
                    yield terminal.declared.lv_type


def module_types(module: NetlistModule, *, verbose: bool) -> Iterator[LVType]:
    """Every type the document of ``module`` writes, the VI's own copies first:
    the connector pane and the body, then (verbose) the connector pane of each
    dependency, which holds the dependency's copy."""
    for t in module.connector_pane.terminals:
        if t.lv_type is not None:
            yield t.lv_type
    yield from _body_types(module.body)
    if verbose:
        for dep in module.dependencies:
            for t in dep.interface:
                if t.lv_type is not None:
                    yield t.lv_type


def _entry_copy(copies: list[LVType]) -> LVType:
    """The copy of one identity its ``types:`` entry holds: the first (the VI's
    own before a dependency's). The entry is a control's type, so when the first is
    a wire's (a ring as its number, a reference without its control's record) a
    later copy of the same structure that is a control's replaces it."""
    first = copies[0]
    if wire_view(first) is not first:
        return first
    for copy in copies[1:]:
        shown = wire_view(copy)
        if shown is not copy and types_equal(shown, first):
            return copy
    return first


def collect_named_types(module: NetlistModule, *, verbose: bool) -> dict[str, LVType]:
    """Every named type the document of ``module`` needs an entry for, by
    identity, sorted. Each VI file holds its own copy of a typedef, so the entry is
    the VI's own copy (``_entry_copy``); a dependency's copy that differs is
    written where it stands (``Departing``)."""
    copies: dict[str, list[LVType]] = {}
    for lv_type in module_types(module, verbose=verbose):
        for identity, named in iter_named_subtypes(lv_type):
            copies.setdefault(identity, []).append(named)
    return {identity: _entry_copy(copies[identity]) for identity in sorted(copies)}


def control_view(
    lv_type: LVType,
    entry_of: Callable[[str], LVType | None],
    _open: frozenset[str] = frozenset(),
) -> LVType:
    """``lv_type`` with each typedef in it that is the wire view of its ``types:``
    entry replaced by that entry: the type of a control or constant, which keeps a
    ring's items and a reference's record, rebuilt from the wire's type (spec
    §10.2). A typedef whose copy is not the entry's wire view stays as it is, and so
    does everything that is not a typedef. ``entry_of`` gives an identity's entry,
    None for none; a type with nothing to replace comes back unchanged (the same
    object)."""
    identity = named_identity(lv_type)
    if identity is None:
        return _members_in_control_view(lv_type, entry_of, _open)
    if identity not in _open:
        entry = entry_of(identity)
        if entry is not None and types_equal(lv_type, wire_view(entry)):
            return entry
    return _members_in_control_view(lv_type, entry_of, _open | {identity})


def _members_in_control_view(
    lv_type: LVType, entry_of: Callable[[str], LVType | None], open_: frozenset[str]
) -> LVType:
    """``lv_type`` with ``control_view`` applied to the members ``wire_view``
    reaches: an element, a value and a cluster's fields."""
    changes: dict[str, Any] = {}
    if lv_type.element_type is not None:
        element = control_view(lv_type.element_type, entry_of, open_)
        if element is not lv_type.element_type:
            changes["element_type"] = element
    if lv_type.value_type is not None:
        value = control_view(lv_type.value_type, entry_of, open_)
        if value is not lv_type.value_type:
            changes["value_type"] = value
    if lv_type.kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF) and lv_type.fields:
        fields = [
            f
            if f.type is None
            else dataclasses.replace(f, type=control_view(f.type, entry_of, open_))
            for f in lv_type.fields
        ]
        if any(new.type is not old.type for new, old in zip(fields, lv_type.fields)):
            changes["fields"] = fields
    return dataclasses.replace(lv_type, **changes) if changes else lv_type


@dataclasses.dataclass(frozen=True)
class Departing:
    """The ``Expansion`` that writes a named type by its structure when its copy
    is not the one its ``types:`` entry holds, so that reading the name would give
    another type (spec §10.2); a copy that equals the entry is written by name.
    The entry is a control's type, so at a position a wire carries (``wire``) the
    copy is compared with the entry's wire view."""

    entries: Mapping[str, LVType]
    wire: bool = False

    def __call__(self, named: LVType) -> bool:
        identity = named_identity(named)
        entry = self.entries.get(identity) if identity is not None else None
        if entry is None or entry is named:
            return False
        return not types_equal(named, wire_view(entry) if self.wire else entry)

    @property
    def control(self) -> Expansion:
        return Departing(self.entries)


def render_lvnet_named_types(
    named: dict[str, LVType],
    lines: list[str],
    repeats: Naming | None = None,
    expansion: Expansion | None = None,
) -> None:
    """The ``types:`` section for ``named`` (identity -> type): one
    ``type '<identity>' : <definition>`` line per entry, in the given
    order (a nested named type whose copy is not its own entry is written by its
    structure, ``expansion``), then one for each generated name ``repeats`` wrote
    (spec §10.2: an unnamed type written twice), sorted by type word and number.
    Appends nothing
    (no empty header) when there is no entry. Shared by a VI's section and a
    ``.ctl`` document's, so an entry has one spelling."""
    entries = [
        (identity, definition_text(t, expansion)) for identity, t in named.items()
    ]
    if repeats is not None:
        entries.extend(repeats.entries())
    if not entries:
        return
    lines.append(_TYPES_HEADER_LINE)
    for name, definition in entries:
        lines.append(
            f"{_ENTRY_INDENT}{_TYPE_ENTRY_WORD} {quote_name(name)}"
            f"{_LVNET_TYPE_SEP}{definition}"
        )
