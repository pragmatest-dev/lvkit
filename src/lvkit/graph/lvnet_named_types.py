"""Which types the ``types :`` section names, and how it is written (spec §10.2).

A NAMED type is one that carries a typedef identity (``LVType.typedef_name``): it
is written ``TypeDef{'<identity>'}`` wherever it stands and defined once in
``types :``, as ``type '<identity>' : <definition>``. A class is identified by its
``classname`` and has no entry. Verbose lists every named type reachable from any
type the document writes, sorted by identity; terse lists the ones its own lines
write (it leaves out the connector panes of ``uses :``).
"""

from __future__ import annotations

from collections.abc import Iterator

from ..library_folders import library_location
from ..models import LVType, LVTypeKind, _is_error_cluster, _strip_typedef_stem
from ..string_literal import quote_name
from .lvnet_drives import structure_tunnel_declarations
from .lvnet_grammar import (
    _LVNET_ANNOTATION_SEP,
    _LVNET_INDENT,
    _LVNET_TYPE_SEP,
    _LVNET_TYPEDEF_NAV_PREFIX,
    _TYPES_HEADER_LINE,
)
from .lvnet_type_write import definition_text
from .netlist_models import (
    EtaMerge,
    MuMerge,
    NetlistConstant,
    NetlistInstance,
    NetlistItem,
    NetlistModule,
    NetlistScope,
)

_TYPE_ENTRY_WORD = "type"
_ENTRY_INDENT = _LVNET_INDENT * 2


def lvnet_named_stem(lv_type: LVType) -> str | None:
    """This type's own bare stripped display name IFF it is one of the NAMED
    kinds (enum/ring/cluster/typedef_ref/scalar) with a real ``typedef_name``
    -- the SAME check ``LVType.type_descriptor(expand_named=False)`` applies to
    decide when to collapse to a bare name. A typedef of a single value
    (``LVType.is_named_scalar``) is named too. ``None`` for an anonymous type, an
    unwrapped primitive, a class identity and an error cluster."""
    if lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        if not lv_type.typedef_name:
            return None
        return _strip_typedef_stem(lv_type.typedef_name)
    if lv_type.kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF):
        if not lv_type.typedef_name or _is_error_cluster(lv_type):
            return None
        return _strip_typedef_stem(lv_type.typedef_name)
    if lv_type.is_named_scalar():
        return _strip_typedef_stem(lv_type.typedef_name or "")
    return None


def named_identity(lv_type: LVType) -> str | None:
    """The typedef identity of ``lv_type``, None for a type that has none."""
    return lv_type.typedef_name or None


def _member_types(lv_type: LVType) -> Iterator[LVType]:
    """The types ``lv_type``'s text writes inside itself."""
    if lv_type.unreadable is not None or lv_type.dotnet_type is not None:
        return
    if lv_type.kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF):
        if not _is_error_cluster(lv_type):
            for f in lv_type.fields or ():
                if f.type is not None:
                    yield f.type
        return
    if lv_type.element_type is not None:
        yield lv_type.element_type
    if lv_type.value_type is not None:
        yield lv_type.value_type
    for row in lv_type.event_rows or ():
        if row.type is not None:
            yield row.type


def iter_named_subtypes(
    lv_type: LVType,
    _visited: set[int] | None = None,
    *,
    claimed: dict[str, LVType] | None = None,
) -> Iterator[tuple[str, LVType]]:
    """Every NAMED type reachable from ``lv_type`` -- itself (if named) plus
    every named type nested inside it, whether or not ``lv_type`` is named. An
    error cluster is opaque (``Error``) and a .NET type is one name, so nothing
    is descended into there. ``_visited`` (by ``id()``) guards a self-referential
    ``LVType`` graph. ``claimed`` (identity -> the occurrence the caller keeps)
    makes the walk follow only what the entries spell: a named type another
    occurrence already holds is neither yielded nor descended into."""
    if _visited is None:
        _visited = set()
    if id(lv_type) in _visited:
        return
    _visited.add(id(lv_type))
    identity = named_identity(lv_type)
    if identity is not None:
        if claimed is not None and claimed.get(identity, lv_type) is not lv_type:
            return
        yield identity, lv_type
    for member in _member_types(lv_type):
        yield from iter_named_subtypes(member, _visited, claimed=claimed)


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
            for _, _, declared in structure_tunnel_declarations(item):
                if declared.lv_type is not None:
                    yield declared.lv_type
            for out in item.outputs:
                if isinstance(out, EtaMerge | MuMerge) and (
                    out.tunnel_type.lv_type is not None
                ):
                    yield out.tunnel_type.lv_type


def module_types(module: NetlistModule, *, verbose: bool) -> Iterator[LVType]:
    """Every type the document of ``module`` writes: the connector pane and the
    body, and (verbose) the connector pane of each dependency."""
    for t in module.connector_pane.terminals:
        if t.lv_type is not None:
            yield t.lv_type
    if verbose:
        for dep in module.dependencies:
            for t in dep.interface:
                if t.lv_type is not None:
                    yield t.lv_type
    yield from _body_types(module.body)


def collect_named_types(module: NetlistModule, *, verbose: bool) -> dict[str, LVType]:
    """Every named type the document of ``module`` needs an entry for, by
    identity (the first occurrence wins), sorted."""
    seen: dict[str, LVType] = {}
    for lv_type in module_types(module, verbose=verbose):
        for identity, named in iter_named_subtypes(lv_type, claimed=seen):
            seen.setdefault(identity, named)
    return dict(sorted(seen.items()))


def typedef_nav(typedef_path: str) -> str:
    """A typedef's recorded path as an entry shows it: its library path when it was
    recorded from an installation folder (``<vilib>/...``), else ``./`` and the
    path as recorded."""
    library = library_location(None, (), typedef_path)
    if library is not None:
        return "/".join(library)
    return _LVNET_TYPEDEF_NAV_PREFIX + typedef_path


def render_lvnet_named_types(named: dict[str, LVType], lines: list[str]) -> None:
    """The ``types :`` section for ``named`` (identity -> type): one
    ``type '<identity>' : <definition>[ ; ./path]`` line per entry, in the given
    order. Appends nothing (no empty header) when ``named`` is empty. Shared by a
    VI's section and a ``.ctl`` document's, so an entry has one spelling."""
    if not named:
        return
    lines.append(_TYPES_HEADER_LINE)
    for identity, lv_type in named.items():
        path = (
            f"{_LVNET_ANNOTATION_SEP}{typedef_nav(lv_type.typedef_path)}"
            if lv_type.typedef_path
            else ""
        )
        lines.append(
            f"{_ENTRY_INDENT}{_TYPE_ENTRY_WORD} {quote_name(identity)}"
            f"{_LVNET_TYPE_SEP}{definition_text(lv_type)}{path}"
        )


def lvnet_ambiguous_named_types(module: NetlistModule) -> frozenset[str]:
    """Every identity that resolves to MORE THAN ONE DISTINCT structure somewhere
    in the verbose document of ``module`` -- the same nominal typedef (a User
    Event's Variant-typed data field) carrying a different concrete structure at
    different places, observed on a real corpus VI (``WaveGen.vi``'s
    ``Event Data.ctl``).

    The section holds one entry per identity, so for one of these that entry
    cannot be faithful to every occurrence. ``compare_models`` takes this set and
    compares such a name by name alone (spec §10.2, "A known lossy corner")."""
    seen_defs: dict[str, str] = {}
    ambiguous: set[str] = set()
    for lv_type in module_types(module, verbose=True):
        for identity, named in iter_named_subtypes(lv_type):
            definition = definition_text(named)
            prior = seen_defs.setdefault(identity, definition)
            if prior != definition:
                ambiguous.add(identity)
    return frozenset(ambiguous)
