"""Diff two VI versions into a body (``text`` | ``json`` | ``html``).

The shared core behind ``lvkit diff`` AND the MCP ``diff`` tool — both are thin
callers of this; the load+project logic lives here, never duplicated in a
surface. It ORCHESTRATES two layers: the diff ENGINE (``graph.diff`` — the
change set over two graphs, render-agnostic) and, for ``html``, the RENDERER
(``render_vi`` + ``build_diff_viewer``). It sits ABOVE both — which is why it
can't live in ``graph.diff``: the engine must never import render (that would be
an import cycle). ``text``/``json`` never touch the renderer.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import NamedTuple

from lvkit.library_folders import Folders, SearchEntries

from .catalog_stamp import CatalogKey
from .load_mode import LoadMode
from .render_view import is_control
from .run_report import Problem, RunSettings


class DiffBody(NamedTuple):
    """One ``diff_vi_files`` result: the rendered ``body`` plus each side's
    fully-qualified display name (e.g. ``Class.lvclass:vi.vi``) — ALREADY
    resolved from the graphs this function had to load anyway, so surfacing
    them costs nothing extra. Lets a cache layer (``output_cache.cached_diff``)
    persist VI identity alongside the body without a second graph load just to
    recover it later (see #114's follow-up: the MCP ``diff`` tool used to fall
    back to a bare, collision-prone filename on every call because the richer
    name seemed to require re-loading on a cache HIT — it doesn't, the miss
    that built the cached body already had it)."""

    body: str
    before_name: str
    after_name: str
    dependencies: tuple[Path, ...] = ()
    problems: tuple[Problem, ...] = ()
    catalog_keys: frozenset[CatalogKey] = frozenset()


def diff_vi_files(
    before_path: Path,
    after_path: Path,
    *,
    fmt: str = "html",
    verbose: bool = False,
    before_ref: str | None = None,
    after_ref: str | None = None,
    mode: LoadMode = LoadMode.MINIMAL,
    vilib_root: Folders = None,
    userlib_root: Folders = None,
    instrlib_root: Folders = None,
    search_path: SearchEntries = None,
    before_original: Path | None = None,
    after_original: Path | None = None,
    warm_index: bool = True,
    run_settings: RunSettings | None = None,
) -> DiffBody | None:
    """Diff two VI versions -> a :class:`DiffBody` (the body string in ``fmt``
    plus each side's qualified name).

    ``before_path`` is the BEFORE side, ``after_path`` the AFTER. Loads both with
    one ``mode`` and the same library roots, then projects the UID-keyed change set:
    ``"text"`` (``format_diff``), ``"json"`` (``diff_to_dict``), or ``"html"``
    (the ``build_diff_viewer`` visual with both sides' faithful, theme-reactive
    SVGs). ``before_ref``/``after_ref`` are optional labels (e.g. git refs) for
    the html title. ``before_original``/``after_original`` name the file a
    side is a copy of (see ``InMemoryVIGraph.load_vi``). Returns ``None`` ONLY
    when an ``html`` render declines because required diagram geometry is
    missing. ``warm_index`` upserts both
    VIs' facts into their project index (best-effort; set ``False`` to skip).
    Both sides are VIs or both are ``.ctl`` controls (a ``ValueError`` otherwise);
    a control pair is diffed by its front panel alone."""
    if is_control(before_path) != is_control(after_path):
        raise ValueError(
            "cannot diff a control against a VI: "
            f"{before_path.name} and {after_path.name}"
        )
    if is_control(before_path):
        return _diff_controls(
            before_path,
            after_path,
            fmt=fmt,
            before_ref=before_ref,
            after_ref=after_ref,
            vilib_root=vilib_root,
            userlib_root=userlib_root,
            instrlib_root=instrlib_root,
            search_path=search_path,
            before_original=before_original,
            after_original=after_original,
        )
    from .catalog_keys import catalog_keys
    from .graph import load_vi_by_path
    from .graph.diff import (
        diff_to_dict,
        diff_uid,
        format_diff,
        netlist_diff_rows,
        rows_to_json,
    )

    layout = fmt != "text"

    # Path IS a VI's identity: load_vi_by_path returns load_vi's OWN key for
    # the exact file requested, never re-derived from the bare filename (which
    # would collide across two same-named VIs -- routine under LabVIEW
    # dynamic dispatch, where every class's override of a method is literally
    # "run.vi").
    graph_a, name_a = load_vi_by_path(
        before_path,
        mode,
        vilib_root=vilib_root,
        userlib_root=userlib_root,
        instrlib_root=instrlib_root,
        search_path=search_path,
        layout=layout,
        run_settings=run_settings,
        original_path=before_original,
    )
    graph_b, name_b = load_vi_by_path(
        after_path,
        mode,
        vilib_root=vilib_root,
        userlib_root=userlib_root,
        instrlib_root=instrlib_root,
        search_path=search_path,
        layout=layout,
        run_settings=run_settings,
        original_path=after_original,
    )

    if warm_index:
        from .index.build import warm_index_for_vi

        warm_index_for_vi(graph_a, name_a, before_path)
        warm_index_for_vi(graph_b, name_b, after_path)

    problems = tuple(graph_a.problems() + graph_b.problems())
    keys = catalog_keys(graph_a, name_a) | catalog_keys(graph_b, name_b)

    # DISPLAY-only names (qualified, never the vi_key = absolute source path).
    # name_a/name_b stay the vi_key for every graph op below (render, diff_uid,
    # diff_to_dict) -- display_a/display_b are read-only labels, computed once
    # here so every fmt branch (not just html) can return them for free.
    display_a = graph_a.vi_display_name(name_a)
    display_b = graph_b.vi_display_name(name_b)
    dependencies = tuple(
        sorted(
            graph_a.get_dependency_paths(name_a) | graph_b.get_dependency_paths(name_b),
            key=str,
        )
    )

    if fmt == "text":
        body = format_diff(graph_a, graph_b, name_a, name_b, verbose=verbose) or ""
        return DiffBody(body, display_a, display_b, dependencies, problems, keys)
    if fmt == "json":
        body = json.dumps(diff_to_dict(graph_a, graph_b, name_a, name_b), indent=2)
        return DiffBody(body, display_a, display_b, dependencies, problems, keys)

    # html — both diagrams render "auto" so the viewer's light/dark toggle can
    # re-theme them (a baked palette couldn't respond to the data-theme flip).
    from .render import render_vi
    from .render.diff_viewer import DiffPanels, build_diff_viewer
    from .render.front_panel import render_vi_front_panel

    before_svg = render_vi(graph_a, name_a, interactive=False, theme_mode="auto")
    after_svg = render_vi(graph_b, name_b, interactive=False, theme_mode="auto")
    if before_svg is None or after_svg is None:
        return None
    panel_before = render_vi_front_panel(
        graph_a, name_a, interactive=False, theme_mode="auto"
    )
    panel_after = render_vi_front_panel(
        graph_b, name_b, interactive=False, theme_mode="auto"
    )
    panels = (
        DiffPanels(panel_before, panel_after)
        if panel_before is not None and panel_after is not None
        else None
    )
    cmap = diff_uid(graph_a, graph_b, name_a, name_b)
    rows = netlist_diff_rows(graph_a, graph_b, name_a, name_b)

    # Rewrite each change's ``full_id`` prefix from the vi_key to the qualified
    # display name — its intended form ("Class.lvclass:vi.vi::uid") — so the
    # serialized change-map never carries the source path. Synthetic ids (no
    # vi_key prefix) are left untouched; the viewer keys on ``uid``, not full_id.
    for c in cmap.changes:
        if c.full_id.startswith(f"{name_a}::"):
            c.full_id = display_a + c.full_id[len(name_a) :]
        elif c.full_id.startswith(f"{name_b}::"):
            c.full_id = display_b + c.full_id[len(name_b) :]

    def _label(name: str, ref: str | None) -> str:
        return f"{name} ({ref})" if ref else name

    before_label = _label(display_a, before_ref)
    after_label = _label(display_b, after_ref)
    title = (
        before_label
        if before_label == after_label
        else f'{before_label} <span class="t-arr">&#8594; {after_label}</span>'
    )
    body = build_diff_viewer(
        cmap,
        before_svg,
        after_svg,
        title=title,
        before_label=before_label,
        after_label=after_label,
        netlist_rows=rows_to_json(rows),
        panels=panels,
    )
    return DiffBody(body, display_a, display_b, dependencies, problems, keys)


def _diff_controls(
    before_path: Path,
    after_path: Path,
    *,
    fmt: str,
    before_ref: str | None,
    after_ref: str | None,
    vilib_root: Folders,
    userlib_root: Folders,
    instrlib_root: Folders,
    search_path: SearchEntries,
    before_original: Path | None,
    after_original: Path | None,
) -> DiffBody | None:
    """Diff two versions of a ``.ctl`` control: the changes of its front panel,
    field by field (``text`` | ``json``), or the two panels in the viewer
    (``html``), with no tab."""
    from .graph import load_ctl_by_path
    from .graph.diff import (
        ctl_diff_rows,
        ctl_diff_to_dict,
        ctl_diff_uid,
        format_ctl_diff,
        rows_to_json,
    )

    roots = {
        "vilib_root": vilib_root,
        "userlib_root": userlib_root,
        "instrlib_root": instrlib_root,
        "search_path": search_path,
    }
    graph_a, key_a = load_ctl_by_path(
        before_path, original_path=before_original, **roots
    )
    graph_b, key_b = load_ctl_by_path(after_path, original_path=after_original, **roots)
    display_a = graph_a.get_typedef(key_a).name
    display_b = graph_b.get_typedef(key_b).name
    problems = tuple(graph_a.problems() + graph_b.problems())
    dependencies = tuple(
        sorted(
            graph_a.get_dependency_paths(key_a) | graph_b.get_dependency_paths(key_b),
            key=str,
        )
    )

    def body(text: str) -> DiffBody:
        return DiffBody(text, display_a, display_b, dependencies, problems)

    if fmt == "text":
        return body(format_ctl_diff(graph_a, graph_b, key_a, key_b))
    if fmt == "json":
        return body(
            json.dumps(ctl_diff_to_dict(graph_a, graph_b, key_a, key_b), indent=2)
        )

    from .render.diff_viewer import build_diff_viewer
    from .render.front_panel import render_ctl_front_panel
    from .render.picture_tabs import PICTURE_FRONT_PANEL

    before_svg = render_ctl_front_panel(
        graph_a, key_a, interactive=False, theme_mode="auto"
    )
    after_svg = render_ctl_front_panel(
        graph_b, key_b, interactive=False, theme_mode="auto"
    )
    if before_svg is None or after_svg is None:
        return None
    cmap = ctl_diff_uid(graph_a, graph_b, key_a, key_b)
    before_label = f"{display_a} ({before_ref})" if before_ref else display_a
    after_label = f"{display_b} ({after_ref})" if after_ref else display_b
    title = (
        before_label
        if before_label == after_label
        else f'{before_label} <span class="t-arr">&#8594; {after_label}</span>'
    )
    return body(
        build_diff_viewer(
            cmap,
            before_svg,
            after_svg,
            title=title,
            before_label=before_label,
            after_label=after_label,
            netlist_rows=rows_to_json(ctl_diff_rows(graph_a, graph_b, key_a, key_b)),
            first_picture=PICTURE_FRONT_PANEL,
        )
    )
