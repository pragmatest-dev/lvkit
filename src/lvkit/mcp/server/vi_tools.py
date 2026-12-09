"""Deep single-VI tools (loaded on demand): ``read_vi``, ``read_ctl``,
``render``, ``diff``, ``unresolved``.

.. note::
   ``_resolve_target`` lives in the package facade
   (``lvkit.mcp.server.__init__``), not a lower-level module: it reads the
   ``_DEFAULT_ROOTS`` global that tests monkeypatch directly on the
   ``lvkit.mcp.server`` module object (see the facade's module docstring for
   why). This module reaches it via ``import lvkit.mcp.server as _facade``
   (an absolute self-referential import — ``lvkit.mcp.server`` is already in
   ``sys.modules`` by the time this submodule is imported, since the facade
   imports this module as part of its own initialization) and defers the
   attribute lookup to call time, inside the tool bodies below, so no import
   ordering between the facade and this module is required.
"""

from __future__ import annotations

import functools
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import lvkit.mcp.server as _facade

from ... import __version__, lv_detect
from ..._data import lvnet_guide
from ...build_options import BuildOptions
from ...graph import InMemoryVIGraph, load_ctl_by_path, load_vi_by_path
from ...graph.llb_members import file_is_present
from ...graph.lvnet_typedef import render_lvnet_typedef
from ...graph.netlist import build_netlist_from_graph, netlist_to_dict, render_lvnet
from ...graph.netlist_json import typedef_to_dict
from ...index.build import warm_all_loaded
from ...input_path import InputNotFound, is_stored_path, resolve_input
from ...library_folders import run_folders
from ...load_mode import LoadMode
from ...lv_detect import DetectedLabVIEW
from ...output_cache import (
    cached_diff,
    cached_render,
    diff_options_tag,
    diff_slot,
    read_diff_identity,
    read_render_identity,
    render_options_tag,
    render_slot,
)
from ...render_view import RenderView, views_for
from ...run_report import ProblemStage, RunProblems, declined
from ._compat import Context
from .app import mcp
from .problems import new_run, stopped_on, with_problems
from .resolvers import project_store_for
from .tool_work import run_tool_work

_FORMATS = ("json", "lvnet")


def _check_format(format: str) -> None:
    """Reject a ``format`` other than the two the read tools return."""
    if format not in _FORMATS:
        raise ValueError(f"Unknown format {format!r}; expected one of {_FORMATS}")


@functools.cache
def _detected_labview() -> DetectedLabVIEW | None:
    """The installed LabVIEW, looked for once per server process (the search may
    read the registry)."""
    return lv_detect.detect_labview()


def _build(
    vilib: str | list[str] | None,
    userlib: str | list[str] | None,
    instrlib: str | list[str] | None,
    search_path: list[str] | None = None,
    store: Path | None = None,
    no_auto_vilib: bool = False,
) -> BuildOptions:
    """The build options of one tool call: the folders each pseudo path names
    (each resolved, in order; the installed LabVIEW's when ``vilib`` is not given,
    as on the command line, unless ``no_auto_vilib``), the VI Search Path and the
    project store."""

    def _roots(folders: Iterable[Path]) -> tuple[Path, ...]:
        return tuple(p.resolve() for p in folders)

    found = run_folders(
        vilib,
        userlib,
        instrlib,
        auto_detect=not no_auto_vilib,
        detect=_detected_labview,
    )
    return BuildOptions(
        vilib_root=_roots(found.vilib),
        userlib_root=_roots(found.userlib),
        instrlib_root=_roots(found.instrlib),
        search_path=tuple(search_path) if search_path else None,
        project_store=store,
    )


async def _target(
    path: str,
    ctx: Context | None,
    vilib: str | list[str] | None,
    userlib: str | list[str] | None,
    instrlib: str | list[str] | None,
    no_auto_vilib: bool = False,
) -> str:
    """The file or folder a tool's path argument names: a stored path
    (``<userlib>/…``) is found in the tool's own ``vilib``/``userlib``/
    ``instrlib`` folders; any other path may be relative to the client's roots."""
    if not is_stored_path(path):
        return await _facade._resolve_target(path, ctx)
    build = _build(vilib, userlib, instrlib, None, None, no_auto_vilib)
    folders = {
        "<vilib>": build.vilib_root,
        "<userlib>": build.userlib_root,
        "<instrlib>": build.instrlib_root,
    }
    try:
        return str(resolve_input(path, folders))
    except InputNotFound as e:
        tried = "".join(f"\n  tried: {t}" for t in e.tried)
        raise FileNotFoundError(f"Path not found: {path}: {e.reason}{tried}") from e


def _load_one(
    vi_path: str,
    build: BuildOptions | None = None,
    run: RunProblems | None = None,
) -> tuple[InMemoryVIGraph, str]:
    """Load ONE VI (MINIMAL) into a fresh graph and return ``(graph, vi_name)``.

    A MINIMAL load also leaf-loads direct SubVIs, so ``list_vis()`` may hold
    several names; ``vi_name`` is ``load_vi``'s OWN return key for ``vi_path``
    (see ``load_vi_by_path``), never re-derived from the bare filename.
    ``build`` carries the library roots its recorded dependency paths resolve
    against. The problems on the loaded VIs' nodes are collected into ``run``.
    """
    p = Path(vi_path).resolve()
    run = run or new_run(p)
    if not file_is_present(p):
        raise FileNotFoundError(f"VI not found: {vi_path}")
    build = build or BuildOptions()
    # Path IS a VI's identity: load_vi_by_path returns load_vi's OWN key for
    # the exact file requested, never re-derived from p.name (which would
    # collide across two same-named VIs -- routine under LabVIEW dynamic
    # dispatch, where every class's override of a method is literally
    # "run.vi").
    graph, vi_name = load_vi_by_path(
        p,
        LoadMode.MINIMAL,
        vilib_root=build.vilib_root,
        userlib_root=build.userlib_root,
        instrlib_root=build.instrlib_root,
        search_path=build.search_path,
        graph=run.new_graph(),
    )
    # Progressive index: every parse warms the store — a MINIMAL load parses
    # this VI AND its SubVIs, so warm all of them (accumulates as the repo is
    # used). Warming's own failures are problems on the VIs' nodes too.
    warm_all_loaded(graph)
    return graph, vi_name


def _read_vi_work(
    vi_path: str,
    vilib: str | list[str] | None,
    userlib: str | list[str] | None,
    instrlib: str | list[str] | None,
    search_path: list[str] | None,
    format: str,
    verbose: bool,
    no_auto_vilib: bool,
) -> dict[str, Any]:
    run = new_run(vi_path)
    try:
        build = _build(vilib, userlib, instrlib, search_path, None, no_auto_vilib)
        graph, vi_name = _load_one(vi_path, build, run)
        module = build_netlist_from_graph(graph, vi_name)
    except FileNotFoundError:
        raise
    except Exception as exc:
        return stopped_on(run, vi_path, ProblemStage.DESCRIBE, exc)
    if format == "lvnet":
        return with_problems(
            {
                "lvnet": render_lvnet(
                    module,
                    display_name=graph.vi_display_name(vi_name),
                    verbose=verbose,
                )
            },
            run,
        )
    return with_problems(netlist_to_dict(module, verbose=verbose), run)


@mcp.tool()
async def read_vi(
    vi_path: str,
    vilib: str | list[str] | None = None,
    userlib: str | list[str] | None = None,
    instrlib: str | list[str] | None = None,
    search_path: list[str] | None = None,
    format: str = "json",
    verbose: bool = False,
    no_auto_vilib: bool = False,
    timeout: float | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """READ one VI in full — its structure as the **netlist**
    ``{vi, inputs, outputs, components, body}``. This is the "read" to
    ``query``'s "grep": grep the ``node`` view to find WHICH VIs match a
    pattern, then ``read_vi`` a hit to see its actual wiring/dataflow. Loaded
    on demand.

    The netlist is FAITHFUL structure, not an explanation — it is the raw material
    you INTERPRET. When you answer a person about this VI, do not stop at the
    netlist: state, in a sentence, WHAT THE VI DOES — its purpose — synthesized
    from the signature, the SubVI/primitive calls, and the control flow. A bare
    dump of operations is not an answer; the purpose is the answer, backed by
    the structure. (The ``.vi`` is read WITHOUT a LabVIEW license — never tell
    the user to open it in LabVIEW to figure out what it does.)

    The JSON is plain data a ``json.load`` reader understands without lvkit: each
    terminal and value has one ``type`` object whose ``kind`` is LabVIEW's type
    word (``Boolean``, ``I32``, ``Array`` with its ``element``, ``Cluster`` with its
    ``fields``, ``Enum`` with its ``items``, ``Class`` or ``TypeDef`` named by the
    path the VI stores for its file), and each constant, default and case value is
    the JSON value of its type (``true``, ``5``, ``"text"``, an enum item's name,
    nested lists, an object by field name). Boundary ``outputs`` carry a ``source``
    (which producer drives that indicator, or ``null`` if unwired). A wire's source
    names its producer by uid: a node terminal ``{node, terminal, index}``, a
    structure terminal ``{structure, kind, ordinal}`` (``tunnel``,
    ``shift-register``, ...), a control ``{control, terminal_uid}``, or a constant
    carrying its own ``value`` and ``type``. The ``body`` is a tree of node,
    structure (case, loop, sequence, ...), Feedback Node and constant items;
    structures nest their frames' bodies, and ``components`` are the distinct
    subVI/primitive typed interfaces. ``vi_path`` may be
    relative to the client's workspace root. ``vilib``/``userlib``/``instrlib`` are the
    folders a recorded ``<vilib>``/``<userlib>``/``<instrlib>`` dependency path starts
    from (each dependency is found only at the path its caller records).
    ``no_auto_vilib`` turns off finding a locally installed LabVIEW's
    vi.lib/user.lib/instr.lib when ``vilib`` is not given (for
    reproducible, machine-independent runs). ``timeout`` is the seconds the call may
    run before it is stopped and reported as a problem (default 120, or the
    environment variable ``LVKIT_MCP_TIMEOUT_S``; 0 = no limit).

    ``format`` picks the surface: ``"json"`` (default) returns the structured dict
    above (``format: 2``); ``verbose=True`` makes it lossless: it adds the ``uses:``
    dependency manifest (each resolved subVI's own interface), the language and each
    connector-pane terminal's wiring rule, class and uids, so the JSON holds all
    the model holds. ``"lvnet"`` instead returns
    ``{"lvnet": <text>}`` — the same lvnet text as
    ``lvkit describe --format lvnet``: terse by default, or ``verbose=True`` to
    also inline each direct SubVI's connector-pane interface plus a ``types:``
    section. Read the resource ``lvkit://lvnet-guide`` (the lvnet reading
    guide) before interpreting lvnet text."""
    _check_format(format)
    vi_path = await _target(vi_path, ctx, vilib, userlib, instrlib, no_auto_vilib)
    return await run_tool_work(
        _read_vi_work,
        (
            vi_path,
            vilib,
            userlib,
            instrlib,
            search_path,
            format,
            verbose,
            no_auto_vilib,
        ),
        timeout=timeout,
        path=vi_path,
        stage=ProblemStage.DESCRIBE,
        doing="reading",
    )


def _read_ctl_work(
    ctl_path: str,
    vilib: str | list[str] | None,
    userlib: str | list[str] | None,
    instrlib: str | list[str] | None,
    search_path: list[str] | None,
    format: str,
    verbose: bool,
    no_auto_vilib: bool,
) -> dict[str, Any]:
    p = Path(ctl_path).resolve()
    if not p.exists():
        raise FileNotFoundError(f"Control not found: {ctl_path}")
    run = new_run(p)
    build = _build(vilib, userlib, instrlib, search_path, None, no_auto_vilib)
    try:
        graph, key = load_ctl_by_path(
            p,
            graph=run.new_graph(),
            vilib_root=build.vilib_root,
            userlib_root=build.userlib_root,
            instrlib_root=build.instrlib_root,
            search_path=build.search_path,
        )
        info = graph.get_typedef(key)
    except Exception as exc:
        return stopped_on(run, p, ProblemStage.DESCRIBE, exc)
    if format == "lvnet":
        return with_problems(
            {"lvnet": render_lvnet_typedef(info, verbose=verbose)}, run
        )
    return with_problems(typedef_to_dict(info, verbose=verbose), run)


@mcp.tool()
async def read_ctl(
    ctl_path: str,
    vilib: str | list[str] | None = None,
    userlib: str | list[str] | None = None,
    instrlib: str | list[str] | None = None,
    search_path: list[str] | None = None,
    format: str = "json",
    verbose: bool = False,
    no_auto_vilib: bool = False,
    timeout: float | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """READ one ``.ctl`` typedef / custom control in full — its structure as
    ``{format, path, typedef, type, uses, owned_by, status, default}``. The
    ``read_vi`` of a control: ``type`` is the control's own type object (``kind`` is
    LabVIEW's type word: ``Cluster`` with its ``fields``, ``Enum`` with its
    ``items``, ``Array``, ``Boolean``, ...) and ``default`` its saved value as the
    JSON value of that type (an enum default is the item NAME, a cluster an object
    by field name); ``uses`` lists the typedefs/classes it references by the path
    the control stores for each, and ``owned_by`` the files that own it when it was
    loaded with an owner. ``format="lvnet"`` instead returns
    ``{"lvnet": <text>}`` — the lvnet
    ``control-file`` document (the same text as
    ``lvkit describe --format lvnet``): its ``uses``, its
    ``type`` in the lossless type grammar, each field with its ``default``, and
    the ``types:`` section of the named types its fields reach.
    Read the resource ``lvkit://lvnet-guide`` before interpreting lvnet text.

    The ``.ctl`` is read WITHOUT a LabVIEW license — never tell the user to open
    it in LabVIEW. To SEE the control, call ``render`` on the same path. It does not
    report which VIs use the control (a lone control has no callers loaded); ask
    ``query`` for project-wide type use. ``ctl_path`` may be relative to the client's
    workspace root. ``vilib``/``userlib``/``instrlib`` are the folders a recorded
    ``<vilib>``/``<userlib>``/``<instrlib>`` dependency path starts from (each
    dependency is found only at the path its caller records).
    ``no_auto_vilib`` turns off finding a locally installed LabVIEW's
    vi.lib/user.lib/instr.lib when ``vilib`` is not given (for
    reproducible, machine-independent runs). ``timeout`` is the seconds the call may
    run before it is stopped and reported as a problem (default 120, or the
    environment variable ``LVKIT_MCP_TIMEOUT_S``; 0 = no limit)."""
    _check_format(format)
    ctl_path = await _target(ctl_path, ctx, vilib, userlib, instrlib, no_auto_vilib)
    return await run_tool_work(
        _read_ctl_work,
        (
            ctl_path,
            vilib,
            userlib,
            instrlib,
            search_path,
            format,
            verbose,
            no_auto_vilib,
        ),
        timeout=timeout,
        path=ctl_path,
        stage=ProblemStage.DESCRIBE,
        doing="reading",
    )


LVNET_GUIDE_URI = "lvkit://lvnet-guide"


@mcp.resource(
    LVNET_GUIDE_URI,
    name="lvnet reading guide",
    description=(
        "How to read lvnet, the text form read_vi and read_ctl return with "
        'format="lvnet": its sections, terminal lines, wires, nodes, '
        "structures, types, and what verbose adds."
    ),
    mime_type="text/markdown",
)
def lvnet_guide_resource() -> str:
    """The lvnet reading guide, the same page as ``docs/reference/lvnet.md``."""
    return lvnet_guide()

def _render_work(
    vi_path: str,
    vilib: str | list[str] | None,
    userlib: str | list[str] | None,
    instrlib: str | list[str] | None,
    search_path: list[str] | None,
    view: str | None,
    no_auto_vilib: bool,
) -> dict[str, Any]:
    p = Path(vi_path).resolve()
    if not file_is_present(p):
        raise FileNotFoundError(f"File not found: {vi_path}")
    views = views_for(p, view, "html")
    store = project_store_for(p)
    build = _build(vilib, userlib, instrlib, search_path, store, no_auto_vilib)
    roots = build.library_roots()
    # Shared cached core: look up, and only on a miss build + refresh the slot.
    # "auto" theme so the viewer's live light/dark toggle can re-theme it.
    run = new_run(p, store)
    bodies: dict[RenderView, str] = {}
    for picture in views:
        opts = render_options_tag("html", "auto", None, build, view=picture)
        try:
            built = cached_render(
                p,
                fmt="html",
                options=opts,
                version=__version__,
                roots=roots,
                theme_mode="auto",
                run_settings=run.settings,
                view=picture,
                **build.build_kwargs(),
            )
        except Exception as exc:
            return stopped_on(run, p, ProblemStage.RENDER, exc)
        if built is None:
            return stopped_on(run, p, ProblemStage.RENDER, declined(p))
        bodies[picture] = built.body
        run.take(built.problems, announce=False)
    shown = views[0]
    html = bodies[shown]
    # vi_name/vi_path identify the INPUT (#114: a tool result read apart
    # from the call that produced it -- several render/diff calls run
    # concurrently, not serialized -- had no way to say which VI it was
    # for). The qualified name (not a bare filename, which collides across
    # LabVIEW dynamic dispatch's many same-named "run.vi"s) comes from
    # read_render_identity's cache-meta read -- the MISS that just built
    # `html` above already had the graph in hand and stored its name
    # alongside the body, so this is a cheap metadata read, never a second
    # graph load, on either a hit or a miss. Only an old slot written
    # before this field existed falls back to the bare filename.
    name = read_render_identity(p, "html", roots, shown) or p.name
    result: dict[str, Any] = {
        "render_path": str(render_slot(p, "html", roots, shown)),
        "bytes": len(html),
        "vi_name": name,
        "vi_path": str(p),
    }
    if len(views) > 1:
        result["render_paths"] = {
            "block_diagram": str(
                render_slot(p, "html", roots, RenderView.BLOCK_DIAGRAM)
            ),
            "front_panel": str(render_slot(p, "html", roots, RenderView.FRONT_PANEL)),
        }
    return with_problems(result, run)


@mcp.tool()
async def render(
    vi_path: str,
    vilib: str | list[str] | None = None,
    userlib: str | list[str] | None = None,
    instrlib: str | list[str] | None = None,
    search_path: list[str] | None = None,
    view: str | None = None,
    no_auto_vilib: bool = False,
    timeout: float | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Render one VI's **block diagram**, its **front panel**, or both — or a
    ``.ctl`` control's **front panel** — to a self-contained interactive **HTML
    viewer** and return its path: the faithful visual (node positions, wires,
    structures, constants; or the panel's controls, tab pages, splitter panes,
    labels and decorations; or a control's nested clusters, arrays and saved
    values) as it appears in LabVIEW, reconstructed from the ``.vi`` / ``.ctl``
    binary, in a zoom/pan page with a light/dark toggle. This is the tool for
    "show me / draw / what does this look like".

    ``view`` is ``"block-diagram"``, ``"front-panel"``, ``"combined"`` (both
    pictures in one page, switched by a Block Diagram / Front Panel tab) or
    ``"both"`` (two pages). With no ``view`` a VI's page is ``"combined"``. A
    ``.ctl`` has only a front panel, so every ``view`` gives that one picture.
    Any other value is an error.

    Returns ``{render_path, bytes, vi_name, vi_path, status, problems}``:
    ``render_path`` is a
    local ``.html`` file to open in a browser (same shape as ``diff``'s
    output; for ``"both"`` it is the block diagram's, and ``render_paths`` is
    ``{"block_diagram": ..., "front_panel": ...}`` with both files);
    ``vi_name`` (the VI's qualified name, e.g. ``Class.lvclass:vi.vi``)
    and ``vi_path`` identify the INPUT VI this render is of (read these, not
    the request you sent, to tell results apart when several render/diff
    calls are in flight at once). The markup is written to disk,
    NOT inlined — a diagram is large and would flood the context — so
    **relay the path; do NOT read the file back**. You cannot reconstruct this
    geometry from ``read_vi``; only lvkit can.

    lvkit renders and reads ``.vi`` files WITHOUT a LabVIEW license — this tool
    IS how the diagram is produced. NEVER tell the user to open the VI in
    LabVIEW, click a node in LabVIEW, or take a screenshot from LabVIEW; that is
    neither necessary nor available. ``vi_path`` may be relative to the client's
    workspace root. ``vilib``/``userlib``/``instrlib`` are the folders a recorded
    ``<vilib>``/``<userlib>``/``<instrlib>`` dependency path starts from (each
    dependency is found only at the path its caller records).
    ``no_auto_vilib`` turns off finding a locally installed LabVIEW's
    vi.lib/user.lib/instr.lib when ``vilib`` is not given (for
    reproducible, machine-independent runs). ``timeout`` is the seconds the call may
    run before it is stopped and reported as a problem (default 120, or the
    environment variable ``LVKIT_MCP_TIMEOUT_S``; 0 = no limit).
    """
    vi_path = await _target(vi_path, ctx, vilib, userlib, instrlib, no_auto_vilib)
    return await run_tool_work(
        _render_work,
        (
            vi_path,
            vilib,
            userlib,
            instrlib,
            search_path,
            view,
            no_auto_vilib,
        ),
        timeout=timeout,
        path=vi_path,
        stage=ProblemStage.RENDER,
        doing="rendering",
    )


def _diff_work(
    before_vi: str,
    after_vi: str,
    vilib: str | list[str] | None,
    userlib: str | list[str] | None,
    instrlib: str | list[str] | None,
    search_path: list[str] | None,
    no_auto_vilib: bool,
) -> dict[str, Any]:
    pa, pb = Path(before_vi).resolve(), Path(after_vi).resolve()
    for p in (pa, pb):
        if not file_is_present(p):
            raise FileNotFoundError(f"VI not found: {p}")
    store = project_store_for(pa)
    build = _build(vilib, userlib, instrlib, search_path, store, no_auto_vilib)
    opts = diff_options_tag("html", False, None, None, build)
    run = new_run(pb, store)
    try:
        built = cached_diff(
            pa,
            pb,
            fmt="html",
            options=opts,
            version=__version__,
            roots=build.library_roots(),
            run_settings=run.settings,
            **build.build_kwargs(),
        )
    except Exception as exc:
        return stopped_on(run, pa, ProblemStage.DIFF, exc)
    if built is None:
        return stopped_on(run, pb, ProblemStage.DIFF, declined(pb))
    body = built.body
    run.take(built.problems, announce=False)
    # before/after identify the INPUT pair, same shape as --format json's
    # diff_to_dict (#114). The qualified names come from read_diff_identity
    # -- a cache-meta read, never a graph load -- same rationale as
    # render's vi_name above. Falls back to the bare filename only for an
    # old slot written before this field existed.
    names = read_diff_identity(pa, pb, "html", build.library_roots())
    before_name, after_name = names if names is not None else (pa.name, pb.name)
    return with_problems(
        {
            "diff_path": str(diff_slot(pa, pb, "html", build.library_roots())),
            "bytes": len(body),
            "before": {"name": before_name, "path": str(pa)},
            "after": {"name": after_name, "path": str(pb)},
        },
        run,
    )


@mcp.tool()
async def diff(
    before_vi: str,
    after_vi: str,
    vilib: str | list[str] | None = None,
    userlib: str | list[str] | None = None,
    instrlib: str | list[str] | None = None,
    search_path: list[str] | None = None,
    no_auto_vilib: bool = False,
    timeout: float | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Diff two versions of a VI — write a **visual HTML diff** and return its
    path. Compares BEFORE (``before_vi``) to AFTER (``after_vi``), rendering both
    block diagrams with the changes highlighted — the faithful "what changed"
    that you cannot reconstruct from ``read_vi``.

    Returns ``{diff_path, bytes, before, after, status, problems}``:
    ``diff_path`` is a local
    ``.html`` file to open in a browser; ``before``/``after`` are each
    ``{name, path}``, identifying the INPUT pair this diff is of (read these,
    not the request you sent, to tell results apart when several diff/render
    calls are in flight at once). The markup is written, NOT inlined — it's
    large — so
    **relay the path; do NOT read the file back**.

    lvkit diffs ``.vi`` files WITHOUT a LabVIEW license — NEVER suggest opening
    either version in LabVIEW or comparing them by eye there; this tool IS the
    compare. Paths may be relative to the client's workspace root.
    ``vilib``/``userlib``/``instrlib`` are the folders a recorded
    ``<vilib>``/``<userlib>``/``<instrlib>`` dependency path starts from (each
    dependency is found only at the path its caller records).
    ``no_auto_vilib`` turns off finding a locally installed LabVIEW's
    vi.lib/user.lib/instr.lib when ``vilib`` is not given (for
    reproducible, machine-independent runs). ``timeout`` is the seconds the call may
    run before it is stopped and reported as a problem (default 120, or the
    environment variable ``LVKIT_MCP_TIMEOUT_S``; 0 = no limit).
    """
    before_vi = await _target(before_vi, ctx, vilib, userlib, instrlib, no_auto_vilib)
    after_vi = await _target(after_vi, ctx, vilib, userlib, instrlib, no_auto_vilib)
    return await run_tool_work(
        _diff_work,
        (
            before_vi,
            after_vi,
            vilib,
            userlib,
            instrlib,
            search_path,
            no_auto_vilib,
        ),
        timeout=timeout,
        path=after_vi,
        stage=ProblemStage.DIFF,
        doing="comparing",
    )


def _unresolved_work(
    target: str,
    vilib: str | list[str] | None,
    userlib: str | list[str] | None,
    instrlib: str | list[str] | None,
    search_path: list[str] | None,
    no_auto_vilib: bool,
) -> dict[str, Any]:
    from ...unresolved import collect_unresolved

    run = new_run(target)
    build = _build(vilib, userlib, instrlib, search_path, None, no_auto_vilib)
    try:
        items = collect_unresolved(
            target,
            vilib_root=build.vilib_root,
            userlib_root=build.userlib_root,
            instrlib_root=build.instrlib_root,
            search_path=build.search_path,
            run=run,
        )
    except Exception as exc:
        return stopped_on(run, target, ProblemStage.GENERATE, exc)
    return with_problems(
        {
            "items": [
                {
                    "kind": it.kind,
                    "identifier": it.identifier,
                    "name": it.name,
                    "count": it.count,
                    "vi_names": it.vi_names,
                }
                for it in items
            ]
        },
        run,
    )


@mcp.tool()
async def unresolved(
    target: str,
    vilib: str | list[str] | None = None,
    userlib: str | list[str] | None = None,
    instrlib: str | list[str] | None = None,
    search_path: list[str] | None = None,
    no_auto_vilib: bool = False,
    timeout: float | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Every gap under ``target`` (a VI, library, class, or directory): what
    ``lvkit generate`` cannot convert, the same list as its warnings, collected
    in ONE pass. Use before converting a large library to triage the gaps up
    front. Returns ``{items, status, problems}``: ``items`` is a list of
    ``{kind, identifier, name, count, vi_names}`` (kind ∈
    ``unknown_primitive``/``placeholder_primitive``/``unsupported_node``/
    ``unmapped_vilib``/``terminal_mapping``/``unknown_default``/``missing_vi``/
    ``unsupported_vi``); an empty list means no gaps. ``problems`` lists the VIs
    that could not be read or written (they are not gaps). ``target`` may be
    relative to the client's workspace root. ``vilib``/``userlib``/``instrlib``
    are the folders a recorded ``<vilib>``/``<userlib>``/``<instrlib>``
    dependency path starts from (each one folder or several, tried in order);
    ``search_path`` is the VI search path a file not at its recorded path is
    looked for on.
    ``no_auto_vilib`` turns off finding a locally installed LabVIEW's
    vi.lib/user.lib/instr.lib when ``vilib`` is not given (for
    reproducible, machine-independent runs). ``timeout`` is the seconds the call may
    run before it is stopped and reported as a problem (default 120, or the
    environment variable ``LVKIT_MCP_TIMEOUT_S``; 0 = no limit)."""
    target = await _target(target, ctx, vilib, userlib, instrlib, no_auto_vilib)
    return await run_tool_work(
        _unresolved_work,
        (
            target,
            vilib,
            userlib,
            instrlib,
            search_path,
            no_auto_vilib,
        ),
        timeout=timeout,
        path=target,
        stage=ProblemStage.GENERATE,
        doing="listing the gaps of",
    )


__all__ = ["_load_one", "read_vi", "render", "diff", "unresolved"]
