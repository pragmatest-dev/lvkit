"""Describe a ``.ctl`` typedef as text or JSON -- the ``.ctl`` counterpart of
``describe_vi``. Types are shown as LabVIEW types (never a Python annotation)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from lvkit.library_folders import Folders, SearchEntries

from .describe import type_label
from .load_ctl import load_ctl_by_path
from .lvnet_typedef import render_lvnet_typedef
from .netlist_json import typedef_to_dict
from .typedef import (
    TypedefField,
    TypedefInfo,
    TypedefRef,
    default_literal,
    field_default_literal,
    info_default,
    info_elements,
    walk_typedef_fields,
)

_INDENT = "  "


def _default_text(f: TypedefField) -> str:
    """`` = <default>`` for a field's recorded default, or ``''`` when it has none."""
    literal = field_default_literal(f)
    return "" if literal is None else f" = {literal}"


def _field_lines(fields: tuple[TypedefField, ...], depth: int) -> list[str]:
    return [
        f"{_INDENT * w.depth}{w.field.name}: {type_label(w.field.lv_type)}"
        f"{_default_text(w.field)}"
        for w in walk_typedef_fields(fields, depth)
    ]


def _ref_line(ref: TypedefRef, verbose: bool) -> str:
    line = f"{_INDENT}{ref.qualified} ({ref.node_type.value})"
    if verbose and ref.path is not None:
        line += f" -- {ref.path}"
    return line


def describe_typedef(info: TypedefInfo, *, verbose: bool = False) -> str:
    """One typedef as a documentation page: its type, then ``## Values`` (an
    enum / ring's items), ``## Fields`` (a cluster's, with their defaults),
    ``## Uses``, ``## Owned by`` and ``## Used by``. A section with nothing in it
    is left out, so an absent section never reads as "nothing uses this" for a
    control loaded alone. ``verbose`` adds file paths."""
    root = info.root_type
    lines = [f"# {info.name}", ""]
    if verbose:
        lines.append(f"{_INDENT}Path: {info.key}")
    if info.fields:
        lines.append(f"{_INDENT}Cluster ({len(info.fields)} fields)")
    else:
        lines.append(f"{_INDENT}Type: {type_label(root)}")
    root_default = default_literal(
        info_default(info), info.root_type, info_elements(info)
    )
    if root_default is not None:
        lines.append(f"{_INDENT}Default = {root_default}")
    lines.append("")
    if root.values:
        lines.append("## Values")
        for name, item in root.values.items():
            lines.append(f"{_INDENT}{item.value}: {name}")
        lines.append("")
    if info.fields:
        lines.append("## Fields")
        lines.extend(_field_lines(info.fields, 1))
        lines.append("")
    for title, refs in (
        ("Uses", info.uses),
        ("Owned by", info.owned_by),
        ("Used by", info.used_by),
    ):
        if refs:
            lines.append(f"## {title}")
            lines.extend(_ref_line(r, verbose) for r in refs)
            lines.append("")
    return "\n".join(lines).rstrip("\n")


def describe_ctl_file(
    path: Path,
    *,
    fmt: str = "text",
    verbose: bool = False,
    vilib_root: Folders = None,
    userlib_root: Folders = None,
    instrlib_root: Folders = None,
    search_path: SearchEntries = None,
) -> str | dict[str, Any]:
    """Load the ``.ctl`` at ``path`` and describe it: the text page for
    ``fmt="text"``, the JSON shape (:func:`typedef_to_dict`) for ``"json"``, the
    lvnet ``typedef`` document for ``"lvnet"``. The one entry the CLI and the MCP
    ``read_ctl`` tool share; the library roots shape its dependency load.
    ``ValueError`` for an unreadable control; ``FileNotFoundError`` for a
    missing file."""
    graph, key = load_ctl_by_path(
        path,
        vilib_root=vilib_root,
        userlib_root=userlib_root,
        instrlib_root=instrlib_root,
        search_path=search_path,
    )
    info = graph.get_typedef(key)
    if fmt == "json":
        return typedef_to_dict(info, verbose=verbose)
    if fmt == "lvnet":
        return render_lvnet_typedef(info, verbose=verbose)
    return describe_typedef(info, verbose=verbose)
