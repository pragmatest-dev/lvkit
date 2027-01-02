"""Command-line interface for lvkit."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, cast

from .input_path import InputNotFound, is_stored_path, resolve_input
from .library_folders import run_folders

if TYPE_CHECKING:
    from .graph import InMemoryVIGraph
    from .index.model import VIFacts
    from .output_cache import CachedBody
    from .render import ThemeMode
    from .run_report import RunProblems

# Module scope stays LIGHT so a cache-HIT render/diff starts without the graph /
# parser / pylabview stack (~230 ms). ``__version__`` is a plain string;
# ``LoadMode`` comes from the dependency-free ``load_mode`` leaf (not
# ``graph.loading``, which pulls networkx); ``project_store`` is stdlib-only. The
# engine imports (graph, structure, lv_detect, the resolvers) are deferred into
# the specific commands that build/analyze — see the function-local imports.
from . import __version__, cache_paths, staging
from .build_options import BuildOptions
from .cli_input import (
    DESCRIBE_INPUTS,
    DIFF_INPUTS,
    DOCS_INPUTS,
    GENERATE_INPUTS,
    RENDER_INPUTS,
    VISUALIZE_INPUTS,
    input_usage_error,
)
from .cli_run import (
    add_fail_fast_arg,
    command_run,
    finish,
    project_store_for_args,
    run_command,
    stop_on,
)
from .console import use_utf8_output, write_whole_lines
from .load_mode import LoadMode
from .project_store import (
    init_project_store,
    install_claude_skills,
    install_codex_skills,
    install_copilot_skills,
)
from .render_view import VIEW_CHOICES, RenderView, is_control, views_for
from .run_report import (
    EXIT_USAGE,
    CacheWriteError,
    Problem,
    ProblemKind,
    ProblemStage,
    declined,
)
from .vi_files import VI_EXTENSIONS, strip_vi_extension


def _add_load_mode_arg(parser: argparse.ArgumentParser) -> None:
    """Add ``--load-mode {none,minimal,full}`` to a subparser. Each command
    picks its own default when it resolves the value (see _resolve_load_mode)."""
    parser.add_argument(
        "--load-mode",
        choices=[m.value for m in LoadMode],
        default=None,
        help=(
            "How deep to load dependencies: 'none' (this VI only), 'minimal' "
            "(this VI + direct SubVI connector panes + referenced-type fields; "
            "faithful render/diff), or 'full' (whole SubVI/class-method tree). "
            "Defaults per command."
        ),
    )


def _resolve_load_mode(
    args: argparse.Namespace,
    default: LoadMode,
) -> LoadMode:
    """Resolve the effective LoadMode for a command: an explicit ``--load-mode``
    wins, else the command's default."""
    chosen = getattr(args, "load_mode", None)
    return LoadMode(chosen) if chosen else default


def _add_theme_arg(parser: argparse.ArgumentParser) -> None:
    """Add ``--theme {light,dark,auto}`` to a subparser (render/diff)."""
    parser.add_argument(
        "--theme",
        choices=["light", "dark", "auto"],
        default="light",
        help=(
            "Color theme for the emitted SVG/HTML: 'light' (default, the "
            "faithful LabVIEW light diagram), 'dark' (a dark palette baked in "
            "unconditionally), or 'auto' (light by default, dark when the "
            "viewer's OS/editor prefers dark, via prefers-color-scheme)."
        ),
    )


def _add_project_root_arg(parser: argparse.ArgumentParser) -> None:
    """Add --project-root flag to a subparser."""
    parser.add_argument(
        "--project-root",
        default=None,
        metavar="DIR",
        help=(
            "Project root containing a .lvkit/ resolution store. "
            "Defaults to walking up from CWD looking for .lvkit/."
        ),
    )


def _original_path(value: str) -> Path:
    """An ``--original-path`` value: the file a VI copy stands for. Its folder
    must exist (its recorded relative paths start there); the file need not."""
    path = Path(value)
    if not path.parent.is_dir():
        raise argparse.ArgumentTypeError(f"folder not found: {path.parent}")
    return path


_ORIGINAL_PATH_HELP = (
    "The file this VI is a copy of (e.g. a git version written to a temporary "
    "folder): its relative recorded paths are read from {}'s folder, and its "
    "identity and the project its paths are shown in are those of {}. "
    "<vilib>/<userlib>/<instrlib> and absolute paths are unchanged. The folder "
    "must exist."
)


def _add_original_path_arg(
    parser: argparse.ArgumentParser, flag: str = "--original-path"
) -> None:
    """Add an original-path option (see ``_original_path``) to a subparser."""
    parser.add_argument(
        flag,
        type=_original_path,
        default=None,
        metavar="PATH",
        help=_ORIGINAL_PATH_HELP.format("PATH", "PATH"),
    )


def _add_library_root_args(parser: argparse.ArgumentParser) -> None:
    """Add --vilib, --userlib, --instrlib, --search-path and --no-auto-vilib
    flags to a subparser. Each folder flag may be given several times; the
    folders are tried in the order given."""
    parser.add_argument(
        "--vilib",
        action="append",
        default=None,
        metavar="DIR",
        help=(
            "A folder <vilib> names (LabVIEW's vi.lib); give it several times "
            "for several, tried in order. When set, "
            "<vilib> dependency refs resolve to real .vi files, "
            "terminal layouts are captured automatically, and results "
            "are cached to .lvkit/vilib/ for future runs. When omitted, "
            "lvkit tries to auto-detect a local LabVIEW install and use its "
            "vi.lib/user.lib/instr.lib (see `lvkit detect`); pass "
            "--no-auto-vilib to disable that."
        ),
    )
    parser.add_argument(
        "--userlib",
        action="append",
        default=None,
        metavar="DIR",
        help=(
            "A folder <userlib> names (LabVIEW's user.lib); give it several "
            "times for several, tried in order. When set, <userlib> dependency "
            "refs resolve to real .vi files."
        ),
    )
    parser.add_argument(
        "--instrlib",
        action="append",
        default=None,
        metavar="DIR",
        help=(
            "A folder <instrlib> names (LabVIEW's instr.lib); give it several "
            "times for several, tried in order. When set, <instrlib> dependency "
            "refs resolve to real .vi files."
        ),
    )
    parser.add_argument(
        "--search-path",
        action="append",
        default=None,
        metavar="ENTRY",
        help=(
            "One entry of LabVIEW's VI Search Path: a folder, or <topvi>, "
            "<foundvi>, <vilib>, <userlib> or <instrlib>. Give it several "
            "times, in priority order. A file not at the path its caller "
            "records is looked for in these, with their subfolders, by the "
            "recorded path's tail; the run's summary counts those finds. "
            "Default: <topvi> <foundvi> <vilib> <userlib> <instrlib>."
        ),
    )
    parser.add_argument(
        "--no-auto-vilib",
        action="store_true",
        help=(
            "Disable auto-detection of a locally installed LabVIEW's "
            "vi.lib/user.lib/instr.lib when --vilib is not given. Use this for "
            "reproducible/machine-independent runs (e.g. CI)."
        ),
    )


class LibraryArgs(NamedTuple):
    """The folders each pseudo path names, in order, and the VI Search Path
    (None: LabVIEW's default)."""

    vilib: tuple[Path, ...]
    userlib: tuple[Path, ...]
    instrlib: tuple[Path, ...]
    search_path: tuple[str, ...] | None


def _parse_library_roots(args: argparse.Namespace) -> LibraryArgs:
    """The library folders and VI Search Path from parsed args.

    When --vilib is not given (and --no-auto-vilib was not passed), attempt a
    best-effort auto-detection of a locally installed LabVIEW and use its
    vi.lib / user.lib / instr.lib. Explicit flags always win; detection is
    non-fatal. Parsed once per command: later calls return the same answer.
    """
    parsed = getattr(args, "_library_args", None)
    if parsed is not None:
        return parsed
    entries = getattr(args, "search_path", None)
    search_path = tuple(entries) if entries else None
    folders = run_folders(
        getattr(args, "vilib", None),
        getattr(args, "userlib", None),
        getattr(args, "instrlib", None),
        auto_detect=not getattr(args, "no_auto_vilib", False),
    )
    vilib_root, userlib_root, instrlib_root = (
        folders.vilib,
        folders.userlib,
        folders.instrlib,
    )
    detected = folders.detected
    if detected is not None:
        version = detected.version or "?"
        print(
            f"lvkit: auto-detected LabVIEW {version} vi.lib at "
            f"{detected.vilib_root} ({detected.source})",
            file=sys.stderr,
        )

    args._library_args = LibraryArgs(
        vilib_root, userlib_root, instrlib_root, search_path
    )
    return args._library_args


def _input_path(args: argparse.Namespace, text: str) -> Path | int:
    """The path a command's input ``text`` names, or exit code 2 (message
    printed) when ``text`` is a stored path (``<userlib>/…``) found in no
    configured library folder. Any other text is the path as given."""
    if not is_stored_path(text):
        return Path(text)
    roots = _parse_library_roots(args)
    folders = {
        "<vilib>": roots.vilib,
        "<userlib>": roots.userlib,
        "<instrlib>": roots.instrlib,
    }
    try:
        return resolve_input(text, folders)
    except InputNotFound as e:
        print(f"Error: Path not found: {text}", file=sys.stderr)
        print(f"  {e.reason}", file=sys.stderr)
        for tried in e.tried:
            print(f"  tried: {tried}", file=sys.stderr)
        return EXIT_USAGE


def _configure_library_roots(graph: InMemoryVIGraph, args: argparse.Namespace) -> None:
    """Apply --vilib / --userlib / --instrlib from parsed args to the graph."""
    roots = _parse_library_roots(args)
    vilib_root, userlib_root, instrlib_root, search_path = roots
    if vilib_root or userlib_root or instrlib_root or search_path:
        graph.set_library_roots(
            vilib_root=vilib_root,
            userlib_root=userlib_root,
            instrlib_root=instrlib_root,
            search_path=search_path,
        )


def _index_build(args: argparse.Namespace, run: RunProblems) -> BuildOptions:
    """The library folders and VI Search Path of an index command, for every
    graph its sync builds. ``run``'s labels print a file under one of the
    folders as ``<userlib>/…`` whether or not a graph is built."""
    roots = _parse_library_roots(args)
    build = BuildOptions(
        vilib_root=roots.vilib,
        userlib_root=roots.userlib,
        instrlib_root=roots.instrlib,
        search_path=roots.search_path,
    )
    run.settings.library_roots = {
        "<vilib>": roots.vilib,
        "<userlib>": roots.userlib,
        "<instrlib>": roots.instrlib,
    }
    return build


def main() -> int:
    """Main CLI entry point."""
    use_utf8_output()
    write_whole_lines()
    parser = argparse.ArgumentParser(
        prog="lvkit",
        description="Understand, convert, and document LabVIEW VI files.",
        epilog=(
            "lvkit is an independent, clean-room project, not affiliated with, "
            "authorized by, endorsed by, or sponsored by NI. LabVIEW, NI, and "
            "National Instruments are trademarks of National Instruments "
            "Corporation, used only to identify the file format lvkit reads."
        ),
    )
    parser.add_argument("--version", action="version", version=f"lvkit {__version__}")

    subparsers = parser.add_subparsers(dest="command", help="Command to run")

    # Structure command
    struct_parser = subparsers.add_parser(
        "structure", help="Analyze LabVIEW project structure"
    )
    struct_parser.add_argument(
        "input", help="Directory, .lvproj, .lvlib, or .lvclass file"
    )
    struct_parser.add_argument("--json", action="store_true", help="Output as JSON")
    struct_parser.add_argument(
        "--plan", action="store_true", help="Generate Python structure plan"
    )
    _add_library_root_args(struct_parser)

    # MCP server command
    mcp_parser = subparsers.add_parser(
        "mcp",
        help="Run MCP server for VI analysis",
    )
    mcp_parser.add_argument(
        "--selftest",
        action="store_true",
        help=(
            "Initialize the server and list its tools, then exit (non-zero on "
            "failure). A broken install (e.g. an incompatible mcp version) "
            "otherwise fails silently — the client just registers zero tools. "
            "Use in CI to catch it."
        ),
    )
    mcp_parser.add_argument(
        "dirs",
        nargs="*",
        metavar="DIR",
        help=(
            "Default search root(s) for clients that send no workspace root "
            "(notably Claude Desktop). One or more source-root folders to search "
            "for VIs. Omit when the client provides a workspace root, or to fall "
            "back to the cwd."
        ),
    )

    # Index command - build/refresh the code-understanding facts index
    index_parser = subparsers.add_parser(
        "index",
        help="Build/refresh the code-understanding index for a VI repo",
    )
    index_parser.add_argument(
        "input_path",
        help=(
            "Directory, .lvproj, .lvlib, .lvclass, or .vi file. A single-file "
            "target indexes its ENCLOSING project (nearest .lvkit/ or .git "
            "root), not just that file — the index always covers the whole "
            "repo."
        ),
    )
    index_parser.add_argument(
        "--refresh",
        action="store_true",
        help=(
            "Incrementally refresh an existing index: rebuild only VIs and .ctl "
            "controls whose content hash changed (or that were added), plus VIs "
            "that use a changed control; drop deleted ones and leave the rest "
            "untouched. Falls back to a full build if the repo has never been "
            "indexed."
        ),
    )
    _add_library_root_args(index_parser)
    add_fail_fast_arg(index_parser)

    # Query command - read-only SQL over the facts index
    query_parser = subparsers.add_parser(
        "query",
        help="Run read-only SQL over a repo's code-understanding index",
    )
    query_parser.add_argument(
        "input_path",
        help=(
            "Directory, .lvproj, .lvlib, .lvclass, or .vi file — its enclosing "
            "project's index is queried. Build the index first with "
            "`lvkit index`."
        ),
    )
    query_parser.add_argument(
        "sql",
        nargs="?",
        help=(
            "A single read-only SELECT/WITH over the curated views "
            "(vi, terminal, constant, node, type_use, type, type_field, type_item, "
            "vi_used_type, typedef, typedef_field, typedef_ref, typedef_use, "
            "typedef_type, class_fact, lvproj). "
            'Omit when using --schema. Example: "SELECT name, COUNT(*) AS n '
            "FROM terminal WHERE type_descriptor='Error' AND direction='output' "
            'GROUP BY name ORDER BY n DESC".'
        ),
    )
    query_parser.add_argument(
        "--schema",
        action="store_true",
        help="List the queryable views and their columns, then exit.",
    )
    query_parser.add_argument(
        "--no-refresh",
        action="store_true",
        help=(
            "Query the stored index as-is without first refreshing it. Faster, "
            "but results may be stale if a VI changed since the last build."
        ),
    )
    query_parser.add_argument(
        "--format",
        choices=["table", "json"],
        default="table",
        help="Output format (default: table).",
    )
    _add_library_root_args(query_parser)
    add_fail_fast_arg(query_parser)

    # Graph-op commands - call graph & change impact over the index. The call
    # graph is the node spine's kind='vi' slice (each SubVI-call node's resolved
    # callee_path); these commands compute the transitive closure over it. There
    # is no MCP twin — an MCP client asks the same questions with `query` over
    # node.callee_path (direct hops) + a WITH RECURSIVE (transitive), or reads
    # the precomputed vi.callers_count / vi.impact_score columns.
    _add_graphop_parser(
        subparsers,
        "callers",
        "VIs that call the given VI (who depends on it directly)",
    )
    _add_graphop_parser(
        subparsers,
        "callees",
        "VIs the given VI calls (its direct dependencies)",
    )
    _add_graphop_parser(
        subparsers,
        "blast-radius",
        "Transitive dependents of the given VI — what breaks if you change it",
        depth=True,
    )

    # Describe command - human-readable VI description
    desc_parser = subparsers.add_parser(
        "describe",
        help="Describe a VI's purpose, signature and structure, or a .ctl's type",
    )
    desc_parser.add_argument(
        "input_path",
        help="Path to a .vi/.vim/.vit file, or a .ctl control",
    )
    desc_parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help=(
            "Show full detail within each section (every VI Property, "
            "Health, connector-pane pattern and terminal positions, typed "
            "terminals); with --format lvnet, also each direct subVI's "
            "connector-pane terminals, every stored setting, and every "
            "named type the VI reaches. For a .ctl, adds file paths (text)."
        ),
    )
    desc_parser.add_argument(
        "--format",
        choices=["text", "lvnet", "json"],
        default="text",
        help=(
            "'text' (default) prints the human-readable description; "
            "'lvnet' prints the VI as lvnet text (terse by default; see "
            "-v; also the git-textconv form, see `lvkit setup "
            "--git-textconv`); 'json' emits the netlist as JSON, the same "
            "payload the MCP read_vi tool returns, for a program to parse. "
            "For a .ctl: 'lvnet' prints its `control-file` document and "
            "'json' its structure (the MCP read_ctl payload). "
            "How to read lvnet: "
            "https://pragmatest.com/lvkit/docs/reference/lvnet"
        ),
    )
    _add_project_root_arg(desc_parser)
    desc_parser.add_argument(
        "--dependency-hashes",
        action="store_true",
        help=(
            "Add the SHA-256 of each direct dependency's file to the "
            "dependencies list; needs --format json -v"
        ),
    )
    _add_load_mode_arg(desc_parser)
    _add_original_path_arg(desc_parser)
    _add_library_root_args(desc_parser)

    # Generate command - deterministic AST-based Python generation
    gen_parser = subparsers.add_parser(
        "generate",
        help="Generate Python from VI files using deterministic AST pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Exit codes:\n"
            "  0  every VI converted, no gaps\n"
            "  3  partial: the output was written, but some nodes could not be\n"
            "     converted (each is a warning and a NotImplementedError in the\n"
            "     generated code where the node would run; see `lvkit unresolved`)\n"
            "     or a VI could not be read\n"
            "  1  a VI could not be written, an lvkit error, the package could not\n"
            "     be (two files for one module), or --fail-fast ended the run at\n"
            "     the first problem"
        ),
    )
    gen_parser.add_argument(
        "input_path",
        help="Path to .vi, .lvlib, .lvclass, or directory",
    )
    gen_parser.add_argument(
        "-o",
        "--output",
        default="outputs",
        help="Output directory",
    )
    gen_parser.add_argument(
        "--panel",
        action="store_true",
        help=(
            "Also write each VI's NiceGUI front panel as <vi>_panel.py next to "
            "its module, with the shared 'controls' package at the package root "
            "(needs `pip install lvkit[panel]` only to run the panel). "
            "A control the panel has no widget for is a gap."
        ),
    )
    add_fail_fast_arg(gen_parser)
    gen_parser.add_argument(
        "--source-map",
        action="store_true",
        help="Write a .py.map.json file next to each module of block-diagram code.",
    )
    _add_project_root_arg(gen_parser)
    _add_load_mode_arg(gen_parser)
    _add_library_root_args(gen_parser)

    # Docs command - generate HTML documentation
    docs_parser = subparsers.add_parser(
        "document",
        aliases=["docs"],
        help="Generate HTML documentation for VIs and .ctl type definitions",
    )
    docs_parser.add_argument(
        "input_path",
        help="Path to .vi, .ctl, .lvlib, .lvclass, or directory",
    )
    docs_parser.add_argument(
        "output_dir",
        help="Output directory for HTML files",
    )
    add_fail_fast_arg(docs_parser)
    _add_project_root_arg(docs_parser)
    _add_load_mode_arg(docs_parser)
    _add_library_root_args(docs_parser)

    # Visualize command - interactive graph visualization
    viz_parser = subparsers.add_parser(
        "visualize",
        help="Generate an interactive VI graph (dataflow or dependency network)",
    )
    viz_parser.add_argument(
        "input_path",
        help="Path to .vi, .lvlib, .lvclass, or directory",
    )
    viz_parser.add_argument(
        "-o",
        "--output",
        default="outputs/graph.html",
        help="Output HTML file (default: outputs/graph.html)",
    )
    viz_parser.add_argument(
        "--open",
        action="store_true",
        help="Open in browser after generating",
    )
    viz_parser.add_argument(
        "--mode",
        default="dataflow",
        choices=["dataflow", "deps"],
        help="Graph type: dataflow (operations within VI) or deps (VI dependencies)",
    )
    add_fail_fast_arg(viz_parser)
    _add_project_root_arg(viz_parser)
    _add_load_mode_arg(viz_parser)
    _add_library_root_args(viz_parser)

    # Diff command - compare two VIs
    diff_parser = subparsers.add_parser(
        "diff",
        help="Compare two versions of a VI or of a .ctl control",
    )
    diff_parser.add_argument(
        "vi_a",
        help="Path to the first (before) .vi or .ctl file",
    )
    diff_parser.add_argument(
        "vi_b",
        help="Path to the second (after) file: a .vi when the first is, else a .ctl",
    )
    diff_parser.add_argument(
        "--format",
        choices=["text", "json", "html"],
        default=None,
        help=(
            "Output format: 'text' (concise logical change summary, "
            "stdout/pipe/CI-friendly, default), 'json' (ChangeMap for "
            "scripts/agents/the VSCode extension), or 'html' (self-contained "
            "interactive viewer file)."
        ),
    )
    diff_parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help=(
            "Show the change summary in full depth (VI-interface Signature, "
            "containment expanded into a tree, old->new detail, an "
            "unchanged-node tally) instead of the concise default. Only "
            "affects --format text (a detail level, orthogonal to format)."
        ),
    )
    diff_parser.add_argument(
        "--long",
        action="store_true",
        help="Back-compat alias for --verbose.",
    )
    diff_parser.add_argument(
        "-o",
        "--output",
        default=None,
        metavar="FILE",
        help=(
            "Output file path (used by --format html; default "
            "outputs/vi-diff/<stemA>__<stemB>.html). "
            "text/json print to stdout unless given. "
            "-o - writes the output to stdout, with no 'Wrote' line."
        ),
    )
    diff_parser.add_argument(
        "--open",
        action="store_true",
        help="Render --format html and open it in a browser.",
    )
    diff_parser.add_argument(
        "--before-ref",
        default=None,
        metavar="REV",
        help=(
            "Git revision (or any short tag) for the BEFORE side, appended to "
            "the VI's resolved qualified name — e.g. --before-ref a1b2c3d gives "
            "'TestCase.lvclass:run.vi @ a1b2c3d'. lvkit resolves the name; the "
            "caller (the VS Code custom diff) supplies only the rev, which it "
            "can't infer from a git temp checkout."
        ),
    )
    diff_parser.add_argument(
        "--after-ref",
        default=None,
        metavar="REV",
        help="Git revision for the AFTER side (e.g. 'working tree'), appended "
        "to its qualified name.",
    )
    diff_parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Bypass the output cache: rebuild the diff and refresh the slot.",
    )
    _add_original_path_arg(diff_parser, "--before-original-path")
    _add_original_path_arg(diff_parser, "--after-original-path")
    _add_theme_arg(diff_parser)
    _add_project_root_arg(diff_parser)
    _add_load_mode_arg(diff_parser)
    _add_library_root_args(diff_parser)

    # Setup command - install AI editor skills and create .lvkit/ store
    setup_parser = subparsers.add_parser(
        "setup",
        help="Install AI editor skills and create project-local .lvkit/ store",
    )
    setup_parser.add_argument(
        "directory",
        nargs="?",
        default=".",
        help="Directory in which to create .lvkit/ (default: current directory)",
    )
    setup_parser.add_argument(
        "skills",
        nargs="?",
        choices=["claude", "copilot", "codex", "all"],
        default=None,
        help=(
            "AI agent to install skills for: claude, copilot, codex, or all. "
            "Omit to auto-detect from project layout (CLAUDE.md / .claude/ "
            "for Claude Code; .github/copilot-instructions.md / "
            ".github/instructions/ / .github/skills/ / .github/prompts/ / "
            ".github/agents.md for Copilot; "
            "AGENTS.md / AGENTS.override.md / .agents/ / .codex/ for Codex)."
        ),
    )
    setup_parser.add_argument(
        "--no-skills",
        action="store_true",
        help=(
            "Create the .lvkit/ resolution store and README without installing "
            "any AI editor skills. Use this if you want to add primitive or "
            "vi.lib mappings manually."
        ),
    )
    setup_parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing skill files even if they have local edits",
    )
    setup_parser.add_argument(
        "--git-textconv",
        action="store_true",
        help=(
            "Wire up `git diff`/`git show` on .vi files to render lvkit's "
            "netlist text instead of the raw binary: appends `*.vi "
            "diff=lvkit` to .gitattributes and sets the `diff.lvkit."
            "textconv`/`diff.lvkit.cachetextconv` git config in the current "
            "repo. Does ONLY this — skips the .lvkit/ store + skill install."
        ),
    )
    setup_parser.add_argument(
        "--textconv-format",
        choices=["lvnet", "text", "json"],
        default="lvnet",
        help=(
            "Which `describe` format `--git-textconv` renders in a `git diff`: "
            "'lvnet' (default, the lvnet text surface — most diff-friendly), "
            "'text' (the human summary), or 'json' (the netlist as JSON). The VS "
            "Code extension sets this from the `lvkit.viTextFormat` setting."
        ),
    )

    # Unresolved command - batch-collect every resolution gap
    unresolved_parser = subparsers.add_parser(
        "unresolved",
        help=(
            "List every unknown primitive / unmapped vi.lib VI in a VI, "
            "library, or project — in one pass, instead of one at a time"
        ),
    )
    unresolved_parser.add_argument(
        "input_path",
        help="Path to .vi, .lvlib, .lvclass, .llb, or directory",
    )
    unresolved_parser.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text). json is the machine-readable gap list.",
    )
    unresolved_parser.add_argument(
        "--json",
        action="store_const",
        const="json",
        dest="format",
        help="Same as --format json",
    )
    add_fail_fast_arg(unresolved_parser)
    _add_project_root_arg(unresolved_parser)
    _add_load_mode_arg(unresolved_parser)
    _add_library_root_args(unresolved_parser)

    verify_parser = subparsers.add_parser(
        "verify", help="Check a migration against a JSON evidence manifest"
    )
    verify_parser.add_argument("manifest", type=Path, help="JSON verification manifest")
    verify_parser.add_argument(
        "--run-python", action="store_true", help="Execute trusted generated Python"
    )
    _add_project_root_arg(verify_parser)
    _add_load_mode_arg(verify_parser)
    _add_library_root_args(verify_parser)

    # Detect command
    detect_parser = subparsers.add_parser(
        "detect",
        help="Detect a locally installed LabVIEW and its vi.lib/user.lib",
    )
    detect_parser.add_argument(
        "--json", action="store_true", help="Output detection result as JSON"
    )

    # Render command - faithful block-diagram SVG
    render_parser = subparsers.add_parser(
        "render",
        help="Render a VI's block diagram or a .ctl's front panel to a faithful SVG",
    )
    render_parser.add_argument(
        "input_path",
        help=(
            "Path to a .vi/.vim/.vit file (or _BDHb.xml heap) or a .ctl control, OR a "
            "directory — a directory renders every VI file and .ctl under it into "
            "the cache (a fast 'warm' pass; already-fresh files are skipped)."
        ),
    )
    render_parser.add_argument(
        "-o",
        "--output",
        default=None,
        metavar="PATH",
        help=(
            "Write the output to PATH. Without -o, the render still goes to the "
            "per-user cache (reported by path) — every render warms the cache; "
            "-o is the switch that also writes a file. -o - writes the output to "
            "stdout, with no 'Rendered' line. For a directory input, "
            "-o is an output DIR that mirrors the tree."
        ),
    )
    render_parser.add_argument(
        "--no-cache",
        action="store_true",
        help=(
            "Bypass the output cache: rebuild from scratch and refresh the slot "
            "(use after editing lvkit's renderer without a version bump). "
            "Together with -o the output file is written directly and the "
            "cache is not touched: no staging folder, no cache entry."
        ),
    )
    render_parser.add_argument(
        "--format",
        choices=["svg", "html"],
        default="svg",
        help=(
            "Output format: 'svg' (default, the self-contained diagram) or "
            "'html' (an interactive single-VI viewer page with zoom/pan and a "
            "light/dark diagram-theme toggle)."
        ),
    )
    render_parser.add_argument(
        "--view",
        choices=VIEW_CHOICES,
        default=None,
        help=(
            "Which picture of a VI to draw: 'block-diagram', 'front-panel', "
            "'combined' (both in one file, switched by a tab) or 'both' (two "
            "files: with -o X.svg, X.block-diagram.svg and X.front-panel.svg). "
            "The default is 'combined' for --format html and 'block-diagram' "
            "for svg. A .ctl control has only its front panel."
        ),
    )
    render_parser.add_argument(
        "--ref",
        default=None,
        metavar="REV",
        help=(
            "Git revision (or short tag) appended to the VI's qualified name in "
            "the --format html title — e.g. --ref a1b2c3d gives "
            "'TestCase.lvclass:run.vi @ a1b2c3d'. Lets a caller (VS Code's native "
            "side-by-side diff of two rendered VIs) keep the commit visible; "
            "lvkit resolves the name, the caller supplies only the rev."
        ),
    )
    add_fail_fast_arg(render_parser)
    _add_original_path_arg(render_parser)
    _add_theme_arg(render_parser)
    _add_project_root_arg(render_parser)
    _add_load_mode_arg(render_parser)
    _add_library_root_args(render_parser)

    args = parser.parse_args()
    staging.clean_orphans(cache_paths.global_cache_root())

    commands = {
        "structure": cmd_structure,
        "mcp": cmd_mcp,
        "index": cmd_index,
        "query": cmd_query,
        "callers": cmd_graph_op,
        "callees": cmd_graph_op,
        "blast-radius": cmd_graph_op,
        "describe": cmd_describe,
        "generate": cmd_generate,
        "document": cmd_docs,
        "docs": cmd_docs,
        "visualize": cmd_visualize,
        "diff": cmd_diff,
        "setup": cmd_setup,
        "unresolved": cmd_unresolved,
        "verify": cmd_verify,
        "detect": cmd_detect,
        "render": cmd_render,
    }
    command = commands.get(args.command)
    if command is None:
        parser.print_help()
        return 0
    return run_command(command, args)


def cmd_structure(args: argparse.Namespace) -> int:
    """Handle the structure command."""
    from .cache_paths import LibraryRoots
    from .structure import (
        discover_project_structure,
        discover_structure_from_lvproj,
        generate_python_structure_plan,
        parse_lvclass,
        parse_lvlib,
        structure_vi_paths,
    )

    found = _input_path(args, args.input)
    if isinstance(found, int):
        return found
    input_path = found

    if not input_path.exists():
        print(f"Error: Path not found: {input_path}", file=sys.stderr)
        return 2

    try:
        if input_path.suffix == ".lvclass":
            # Single class
            # The command takes no library folders: this run has none.
            cls = parse_lvclass(input_path, LibraryRoots())
            if args.json:
                data = {
                    "name": cls.name,
                    "path": str(cls.path),
                    "parent_class": cls.parent_class,
                    "private_data": cls.private_data_ctl,
                    "methods": [
                        {
                            "name": m.name,
                            "scope": m.scope,
                            "is_static": m.is_static,
                            "vi_path": m.vi_path,
                        }
                        for m in cls.methods
                    ],
                }
                print(json.dumps(data, indent=2))
            else:
                print(f"Class: {cls.name}")
                if cls.parent_class:
                    print(f"  Inherits: {cls.parent_class}")
                if cls.private_data_ctl:
                    print(f"  Private Data: {cls.private_data_ctl}")
                if cls.methods:
                    print("  Methods:")
                    for m in cls.methods:
                        static = " [static]" if m.is_static else ""
                        print(f"    - {m.name} ({m.scope}){static}")

        elif input_path.suffix == ".lvlib":
            # Single library
            lib = parse_lvlib(input_path)
            if args.json:
                data = {
                    "name": lib.name,
                    "path": str(lib.path),
                    "version": lib.version,
                    "members": [
                        {"name": m.name, "type": m.member_type, "url": m.url}
                        for m in lib.members
                    ],
                }
                print(json.dumps(data, indent=2))
            else:
                print(f"Library: {lib.name}")
                if lib.version:
                    print(f"  Version: {lib.version}")
                if lib.members:
                    print(f"  Members ({len(lib.members)}):")
                    for m in lib.members:
                        print(f"    - {m.name} [{m.member_type}]")

        elif input_path.suffix == ".lvproj" or input_path.is_dir():
            # A .lvproj uses the project's explicit member list; a directory is
            # scanned. Both produce the same structure dict, rendered the same.
            if input_path.suffix == ".lvproj":
                structure = discover_structure_from_lvproj(
                    input_path, LibraryRoots()
                )
            else:
                structure = discover_project_structure(input_path, LibraryRoots())

            if args.plan:
                plan = generate_python_structure_plan(structure)
                print(plan)
            elif args.json:
                vi_paths = structure_vi_paths(structure)
                print(
                    json.dumps(
                        {**structure, "vi_count": len(vi_paths), "vis": vi_paths},
                        indent=2,
                    )
                )
            else:
                print(f"Project Structure: {input_path}")
                lib_vis = sum(
                    1
                    for lib in structure["libraries"]
                    for m in lib["members"]
                    if m["type"] == "VI"
                )
                class_vis = sum(len(c["methods"]) for c in structure["classes"])
                print(f"  Libraries: {len(structure['libraries'])} ({lib_vis} VIs)")
                print(f"  Classes: {len(structure['classes'])} ({class_vis} VIs)")
                print(f"  Standalone VIs: {len(structure['standalone_vis'])}")
                print(f"  Total VIs: {len(structure_vi_paths(structure))}")
                print()
                if structure["classes"]:
                    print("Classes:")
                    for cls in structure["classes"]:
                        methods = len(cls["methods"])
                        print(f"  - {cls['name']} ({methods} methods)")

        else:
            print(f"Error: Unsupported file type: {input_path}", file=sys.stderr)
            return 2

        return 0

    except Exception as e:
        return stop_on(
            command_run(args, input_path), input_path, ProblemStage.STRUCTURE, e
        )


def cmd_mcp(args: argparse.Namespace) -> int:
    """Handle the mcp command - run MCP server (or --selftest)."""
    if getattr(args, "selftest", False):
        from .mcp.server import selftest

        try:
            n = selftest()
        except Exception as e:  # noqa: BLE001 — health check reports any failure
            print(f"MCP selftest FAILED: {e}", file=sys.stderr)
            return 1
        print(f"MCP selftest OK: server initialized, {n} tools listed.")
        return 0

    from .mcp.server import main as mcp_main

    try:
        print("Starting MCP server...", file=sys.stderr)
        mcp_main(getattr(args, "dirs", None) or None)
        return 0
    except KeyboardInterrupt:
        print("\nShutting down MCP server...", file=sys.stderr)
        return 0
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def cmd_index(args: argparse.Namespace) -> int:
    """Handle the index command - build/refresh the facts index for a repo."""
    import time

    from .index.build import sync_index
    from .index.project import resolve_project_files

    found = _input_path(args, args.input_path)
    if isinstance(found, int):
        return found
    start = time.monotonic()
    project_root, vi_paths, ctl_paths = resolve_project_files(found)
    run = command_run(args, root=project_root)
    run.on_stop = lambda report: print(json.dumps(report.to_json(stopped=True)))
    try:
        done = sync_index(
            project_root,
            vi_paths,
            ctl_paths,
            rebuild=not args.refresh,
            run=run,
            build=_index_build(args, run),
        )
    except CacheWriteError as e:
        # Writing the index is what `index` is for: it cannot go on. (A cache
        # write that fails for one VI is that VI's problem, not raised.)
        run.fail(project_root, ProblemStage.CACHE, e)
        print(json.dumps(run.report().to_json(stopped=True)))
        return finish(run, stopped=True)
    summary: dict[str, object] = (
        {
            "rebuilt": len(done.refresh.rebuilt),
            "deleted": len(done.refresh.deleted),
            "total": done.refresh.total,
        }
        if done.refresh is not None
        else {"vis": len(done.facts), "loaded_alone": done.loaded_alone}
    )
    summary["controls"] = done.controls.controls
    summary["ms"] = round((time.monotonic() - start) * 1000)
    # The index IS this command's output: if it could not be written, the run
    # stopped.
    problems = run.report().problems
    nothing_indexed = (
        done.refresh.total == 0 if done.refresh is not None else not done.facts
    )
    stopped = nothing_indexed and any(p.stage is ProblemStage.CACHE for p in problems)
    summary.update(run.report().to_json(stopped))
    print(json.dumps(summary))
    return finish(run, stopped)


def _print_table(columns: list[str], rows: list[list[object]]) -> None:
    """Print a compact aligned text table (empty state = a header + no rows)."""
    cells = [[("" if v is None else str(v)) for v in row] for row in rows]
    widths = [len(c) for c in columns]
    for row in cells:
        for i, c in enumerate(row):
            widths[i] = max(widths[i], len(c))
    print("  ".join(c.ljust(widths[i]) for i, c in enumerate(columns)))
    print("  ".join("-" * w for w in widths))
    for row in cells:
        print("  ".join(c.ljust(widths[i]) for i, c in enumerate(row)))


def _add_graphop_parser(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    name: str,
    help_text: str,
    *,
    depth: bool = False,
) -> None:
    """Add one call-graph/impact subcommand (callers/callees/blast-radius) over
    the node-spine call graph. They share ``vi``/``project`` positionals and the
    freshness + format flags; blast-radius also takes ``--depth``."""
    p = subparsers.add_parser(name, help=help_text)
    p.add_argument(
        "vi",
        help="The VI: a path, a qualified name, or an unambiguous bare name.",
    )
    p.add_argument(
        "project",
        help="Any path inside the repo; its enclosing project's index is used.",
    )
    if depth:
        p.add_argument(
            "--depth",
            type=int,
            default=None,
            help="Bound the search to N hops (default: unbounded).",
        )
    p.add_argument(
        "--format",
        choices=["table", "json"],
        default="table",
        help="Output format (default: table).",
    )
    p.add_argument(
        "--no-refresh",
        action="store_true",
        help="Use the stored index as-is without refreshing first (may be stale).",
    )
    _add_library_root_args(p)
    add_fail_fast_arg(p)


def _record_unindexed(
    vi_paths: list[Path],
    facts: list[VIFacts],
    run: RunProblems,
    no_refresh: bool,
) -> int:
    """Record one problem per project VI the index does not have (a VI missing
    from the index could itself be a caller), and return how many. Identity is the
    resolved path, so stale rows cannot make a partial index look complete; a VI
    that already has a problem in ``run`` (unreadable) is not reported twice."""
    indexed = {Path(f.path) for f in facts}
    known = {p.vi for p in run.report().problems}
    reason = (
        "not in the index; rerun without --no-refresh"
        if no_refresh
        else "not in the index"
    )
    missing = 0
    for path in sorted({p.resolve() for p in vi_paths} - indexed):
        missing += 1
        label = run.settings.label(path)
        if label in known:
            continue
        run.add(
            Problem(
                vi=label,
                key=str(path),
                stage=ProblemStage.INDEX,
                kind=ProblemKind.NOT_INDEXED,
                reason=reason,
            )
        )
    return missing


def cmd_graph_op(args: argparse.Namespace) -> int:
    """Handle callers/callees/blast-radius — typed call-graph ops over the
    node-spine call graph (no MCP twin; an MCP client uses `query` over
    node.callee_path + a recursive CTE, or the vi.callers_count/impact_score
    columns)."""
    from dataclasses import asdict, replace

    from .index.build import sync_index
    from .index.project import resolve_project_files
    from .index.query import (
        VINotFoundError,
        blast_radius,
        get_callees,
        get_callers,
        project_vi_argument,
    )
    from .index.store import load as store_load

    project = _input_path(args, args.project)
    if isinstance(project, int):
        return project
    vi_text = _input_path(args, args.vi)
    if isinstance(vi_text, int):
        return vi_text
    project_root, vi_paths, ctl_paths = resolve_project_files(project)
    run = command_run(args, root=project_root)
    build = _index_build(args, run)
    label = run.settings.label
    if not args.no_refresh:
        sync_index(project_root, vi_paths, ctl_paths, run=run, build=build)
    facts = store_load(project_root)
    if not facts:
        print(
            f"{args.command}: no index for {project_root.name} — build it first "
            "(e.g. `lvkit index`)",
            file=sys.stderr,
        )
        return 1

    vi = project_vi_argument(
        facts,
        str(vi_text.resolve()) if is_stored_path(args.vi) else args.vi,
        project_root,
    )
    try:
        if args.command == "blast-radius":
            br = blast_radius(facts, vi, depth=args.depth)
            missing = _record_unindexed(vi_paths, facts, run, args.no_refresh)
            if missing and not br.dependents:
                return finish(run, stopped=True)
            shown = replace(
                br,
                vi_key=label(br.vi_key),
                dependents=[label(p) for p in br.dependents],
            )
            if args.format == "json":
                print(json.dumps(asdict(shown)))
            else:
                print(
                    f"{shown.impact_score} transitive dependent(s) of {shown.vi_key}:"
                )
                for path in shown.dependents:
                    print(f"  {path}")
            if not br.dependents:
                print(f"note: nothing depends on {args.vi}", file=sys.stderr)
            return finish(run)

        op = get_callers if args.command == "callers" else get_callees
        paths = [label(p) for p in op(facts, vi)]
    except VINotFoundError as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        for candidate in exc.candidates:
            print(f"    {label(candidate)}", file=sys.stderr)
        return 1

    missing = (
        _record_unindexed(vi_paths, facts, run, args.no_refresh)
        if args.command == "callers"
        else 0
    )
    if missing and not paths:
        return finish(run, stopped=True)

    if args.format == "json":
        print(json.dumps(paths))
    else:
        for path in paths:
            print(path)
    if not paths:
        what = "no callers" if args.command == "callers" else "no callees"
        print(f"note: {args.vi} has {what} in the index", file=sys.stderr)
    return finish(run)


def cmd_query(args: argparse.Namespace) -> int:
    """Handle the query command — read-only SQL over a repo's facts index."""
    from dataclasses import asdict

    from .index import sql as isql
    from .index.project import resolve_project_files

    found = _input_path(args, args.input_path)
    if isinstance(found, int):
        return found
    project_root, vi_paths, ctl_paths = resolve_project_files(found)

    if args.schema:
        views = isql.describe_schema()
        if args.format == "json":
            print(json.dumps([asdict(v) for v in views], indent=2))
        else:
            for v in views:
                print(v.name)
                for col in v.columns:
                    print(f"  {col.name}: {col.description}")
        return 0

    if not args.sql:
        print("query: provide a SQL statement, or use --schema", file=sys.stderr)
        return 2

    # Freshness: build the index if cold, else incrementally refresh it, so a
    # query reflects the current files (same policy the MCP server applies).
    # `--no-refresh` skips this to query the stored index as-is (fast, but may
    # be stale if a VI changed since the last build).
    run = command_run(args, root=project_root)
    build = _index_build(args, run)
    if not args.no_refresh:
        from .index.build import sync_index

        sync_index(project_root, vi_paths, ctl_paths, run=run, build=build)

    try:
        res = isql.run_query(project_root, args.sql)
    except isql.QueryError as e:
        print(f"query error: {e}", file=sys.stderr)
        finish(run)  # the summary of the sync that ran first
        return 2

    if args.format == "json":
        print(
            json.dumps(
                {
                    "columns": res.columns,
                    "rows": res.rows,
                    "row_count": res.row_count,
                    "truncated": res.truncated,
                    **run.report().to_json(),
                }
            )
        )
    else:
        _print_table(res.columns, res.rows)
        if res.truncated:
            print(f"... (truncated at {res.row_count} rows)", file=sys.stderr)
    if not res.rows:
        print("note: the query returned no rows", file=sys.stderr)
    return finish(run)


def _describe_ctl(args: argparse.Namespace, input_path: Path) -> int:
    """``describe`` on a ``.ctl`` control: the text page, or ``--format json``."""
    from .graph.describe_typedef import describe_ctl_file

    roots = _parse_library_roots(args)
    vilib_root, userlib_root, instrlib_root, search_path = roots
    try:
        out = describe_ctl_file(
            input_path,
            fmt=getattr(args, "format", "text"),
            verbose=args.verbose,
            vilib_root=vilib_root,
            userlib_root=userlib_root,
            instrlib_root=instrlib_root,
            search_path=search_path,
        )
    except Exception as e:
        return stop_on(
            command_run(args, input_path), input_path, ProblemStage.DESCRIBE, e
        )
    print(out if isinstance(out, str) else json.dumps(out, indent=2))
    return 0


def cmd_describe(args: argparse.Namespace) -> int:
    """Handle the describe command - human-readable VI description."""
    from .graph.describe import describe_vi

    found = _input_path(args, args.input_path)
    if isinstance(found, int):
        return found
    input_path = found
    if args.dependency_hashes and not (args.format == "json" and args.verbose):
        print("Error: --dependency-hashes needs --format json -v", file=sys.stderr)
        return 2
    usage = input_usage_error(input_path, DESCRIBE_INPUTS)
    if usage is not None:
        return usage
    if input_path.suffix.lower() == ".ctl":
        if args.original_path is not None:
            print("Error: --original-path applies to a VI, not a .ctl", file=sys.stderr)
            return 2
        return _describe_ctl(args, input_path)

    run = command_run(args, args.original_path or input_path)
    try:
        from .graph import load_vi_by_path
        from .index.build import warm_all_loaded

        roots = _parse_library_roots(args)
        vilib_root, userlib_root, instrlib_root, search_path = roots
        # Path IS a VI's identity: ``load_vi_by_path`` returns ``load_vi``'s
        # OWN key for the exact file requested, never re-derived from the
        # input's bare leaf name (which would collide across e.g.
        # TestCase.lvclass:run.vi vs TestSuite.lvclass:run.vi).
        graph, vi_name = load_vi_by_path(
            input_path,
            _resolve_load_mode(args, LoadMode.MINIMAL),
            vilib_root=vilib_root,
            userlib_root=userlib_root,
            instrlib_root=instrlib_root,
            search_path=search_path,
            original_path=args.original_path,
            graph=run.new_graph(),
        )

        # Progressive index: every parse warms the store — describe parses this
        # VI (and its SubVIs under MINIMAL), so warm all of them.
        warm_all_loaded(graph)

        fmt = getattr(args, "format", "text")
        if fmt == "json":
            # Same structured netlist the MCP read_vi tool returns — parity
            # so a non-MCP (CLI/CI/skill) consumer gets the structured read too.
            # -v/--verbose additionally surfaces the `uses:` dependency
            # manifest (+ each subVI's interface) and every terminal's
            # structured type -- the JSON counterpart of `--format lvnet`'s
            # verbose elements (see `netlist_to_dict`'s docstring).
            from .graph.netlist import (
                build_netlist_from_graph,
                netlist_to_dict,
            )

            module = build_netlist_from_graph(
                graph, vi_name, dependency_hashes=args.dependency_hashes
            )
            print(json.dumps(netlist_to_dict(module, verbose=args.verbose), indent=2))
        elif fmt == "lvnet":
            # The lvnet text surface (see docs/_internal/design/netlist-
            # language.md). Terse (default) is the compact form; -v/--verbose
            # inlines each direct SubVI's connector-pane interface
            # (MINIMAL-load-friendly) plus a `types:` section,
            # making the render type-rehydratable. Display name is the VI's
            # qualified/display name, never an abspath.
            from .graph.netlist import build_netlist_from_graph, render_lvnet

            module = build_netlist_from_graph(graph, vi_name)
            display_name = graph.vi_display_name(vi_name)
            print(render_lvnet(module, display_name=display_name, verbose=args.verbose))
        else:
            print(describe_vi(graph, vi_name, verbose=args.verbose))

        return finish(run)
    except Exception as e:
        return stop_on(run, input_path, ProblemStage.DESCRIBE, e)


def _detect_ai_editors(root: Path) -> list[str]:
    """Detect which AI editors are configured in the project."""
    editors = []
    if (root / ".claude").is_dir() or (root / "CLAUDE.md").is_file():
        editors.append("claude")
    if (
        (root / ".github" / "copilot-instructions.md").is_file()
        or (root / ".github" / "instructions").is_dir()
        or (root / ".github" / "skills").is_dir()
        or (root / ".github" / "prompts").is_dir()
        or (root / ".github" / "agents.md").is_file()
    ):
        editors.append("copilot")
    if (
        (root / "AGENTS.md").is_file()
        or (root / "AGENTS.override.md").is_file()
        or (root / ".agents").is_dir()
        or (root / ".codex").is_dir()
    ):
        editors.append("codex")
    return editors


def _setup_git_textconv(root: Path, fmt: str = "lvnet") -> int:
    """Wire up ``git diff``/``git show`` on ``.vi`` files to render lvkit's
    ``describe`` text (``lvkit describe --format <fmt>``, default the
    ``lvnet`` text surface) instead of the raw binary blob — the ``lvkit setup
    --git-textconv`` mode.

    Appends a ``diff=lvkit`` line for each VI file extension to the repo's
    ``.gitattributes`` (creating it if missing; a no-op for lines already
    present) and sets the
    ``diff.lvkit.textconv``/``diff.lvkit.cachetextconv`` git config in the
    repo ``root`` belongs to. Requires ``root`` to be inside a git repo —
    reports a clear error and a non-zero exit otherwise (this is a git-only
    feature; there is nothing sensible to do without one).
    """
    repo_toplevel = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        encoding="utf-8",
    )
    if repo_toplevel.returncode != 0:
        print(
            f"Error: {root} is not inside a git repository — "
            "--git-textconv requires git (see `git init`).",
            file=sys.stderr,
        )
        return 1
    repo_root = Path(repo_toplevel.stdout.strip())

    attrs_path = repo_root / ".gitattributes"
    existing = attrs_path.read_text(encoding="utf-8") if attrs_path.is_file() else ""
    for ext in VI_EXTENSIONS:
        attrs_line = f"*{ext} diff=lvkit"
        if attrs_line in existing.splitlines():
            print(f"{attrs_path}: already has `{attrs_line}`")
            continue
        if existing and not existing.endswith("\n"):
            existing += "\n"
        existing += attrs_line + "\n"
        attrs_path.write_text(existing, encoding="utf-8")
        print(f"{attrs_path}: added `{attrs_line}`")

    textconv_cmd = f"lvkit describe --format {fmt}"
    for key, value in (
        ("diff.lvkit.textconv", textconv_cmd),
        ("diff.lvkit.cachetextconv", "true"),
    ):
        result = subprocess.run(
            ["git", "config", key, value],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            encoding="utf-8",
        )
        if result.returncode != 0:
            print(
                f"Error: `git config {key} {value!r}` failed: {result.stderr.strip()}",
                file=sys.stderr,
            )
            return 1
        print(f"git config {key} {value!r}")

    print(
        "\nGit textconv configured. `git diff`/`git show` on VI files "
        "(.vi, .vim, .vit) now render lvkit's netlist text."
    )
    return 0


def cmd_setup(args: argparse.Namespace) -> int:
    """Handle the setup command — install AI skills and create .lvkit/ store."""
    if getattr(args, "git_textconv", False):
        root = Path(args.directory or ".").resolve()
        if not root.is_dir():
            print(f"Error: Not a directory: {root}", file=sys.stderr)
            return 1
        return _setup_git_textconv(root, getattr(args, "textconv_format", "lvnet"))

    # `directory` and `skills` are both optional positionals, so a lone
    # `lvkit setup copilot` binds "copilot" to `directory`. If the only
    # positional given is a skills choice, treat it as the skills target in
    # the current directory (the obvious intent).
    skill_choices = ("claude", "copilot", "codex", "all")
    if args.skills is None and args.directory in skill_choices:
        args.skills = args.directory
        args.directory = "."

    root = Path(args.directory).resolve()
    if not root.is_dir():
        print(f"Error: Not a directory: {root}", file=sys.stderr)
        return 1

    store = init_project_store(root)
    print(f"Initialized .lvkit/ store at {store}")

    if args.no_skills:
        return 0

    # Resolve which editors to install for
    explicit = args.skills
    if explicit == "all":
        editors = ["claude", "copilot", "codex"]
    elif explicit in ("claude", "copilot", "codex"):
        editors = [explicit]
    else:
        # Auto-detect from project layout
        editors = _detect_ai_editors(root)
        if not editors:
            print(
                "No AI agent detected. If you add one later, run `lvkit setup` again. "
                "If you have one that wasn't detected, run `lvkit setup claude`, "
                "`lvkit setup copilot`, or `lvkit setup codex` to install skills "
                "explicitly."
            )
            return 0

    force = getattr(args, "force", False)
    if "claude" in editors:
        try:
            written = install_claude_skills(root, force=force)
        except FileExistsError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        if written:
            print(f"Installed {len(written)} Claude Code skill(s):")
            for p in written:
                print(f"  {p}")
        else:
            print("Claude Code skills already up to date.")
    if "copilot" in editors:
        try:
            copilot_written = install_copilot_skills(root, force=force)
        except FileExistsError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        if copilot_written:
            print(f"Installed {len(copilot_written)} Copilot skill(s):")
            for p in copilot_written:
                print(f"  {p}")
        else:
            print("Copilot skills already up to date.")
    if "codex" in editors:
        try:
            codex_written = install_codex_skills(root, force=force)
        except FileExistsError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        if codex_written:
            print(f"Installed {len(codex_written)} Codex skill(s):")
            for p in codex_written:
                print(f"  {p}")
        else:
            print("Codex skills already up to date.")

    return 0


def cmd_detect(args: argparse.Namespace) -> int:
    """Handle the detect command — report the local LabVIEW install, if any.

    Diagnostic for confirming auto-vilib detection (especially on machines
    with LabVIEW that differ from where the code was written). Always exits 0
    so it can be used in scripts to probe for an install.
    """
    from .lv_detect import detect_labview

    detected = detect_labview()

    if getattr(args, "json", False):
        if detected is None:
            print(json.dumps({"detected": False}, indent=2))
        else:
            print(
                json.dumps(
                    {
                        "detected": True,
                        "version": detected.version,
                        "install_dir": str(detected.install_dir),
                        "vilib_root": str(detected.vilib_root),
                        "userlib_root": (
                            str(detected.userlib_root)
                            if detected.userlib_root
                            else None
                        ),
                        "instrlib_root": (
                            str(detected.instrlib_root)
                            if detected.instrlib_root
                            else None
                        ),
                        "source": detected.source,
                    },
                    indent=2,
                )
            )
        return 0

    if detected is None:
        print(
            "No local LabVIEW detected. Pass --vilib <path-to-vi.lib> "
            "explicitly to resolve <vilib> dependency refs."
        )
        return 0

    print(f"Detected LabVIEW {detected.version or '(unknown version)'}")
    print(f"  install dir : {detected.install_dir}")
    print(f"  vi.lib      : {detected.vilib_root}")
    print(f"  user.lib    : {detected.userlib_root or '(not found)'}")
    print(f"  instr.lib   : {detected.instrlib_root or '(not found)'}")
    print(f"  source      : {detected.source}")
    return 0


def _build_options(
    args: argparse.Namespace,
    roots: LibraryArgs | None = None,
) -> BuildOptions:
    """The build options of a render/diff from CLI args: vi.lib / user.lib /
    instr.lib roots (``roots``, else resolved here), load mode and project
    store. They key the output cache and feed the build."""
    vilib_root, userlib_root, instrlib_root, search_path = (
        roots or _parse_library_roots(args)
    )
    return BuildOptions(
        vilib_root=vilib_root,
        userlib_root=userlib_root,
        instrlib_root=instrlib_root,
        search_path=search_path,
        mode=_resolve_load_mode(args, LoadMode.MINIMAL),
        project_store=project_store_for_args(args),
    )


def _render_options_tag(
    args: argparse.Namespace,
    theme_mode: str,
    ref: str | None,
    build: BuildOptions,
    view: RenderView,
) -> str:
    """The output-cache options key from CLI args — delegates to the shared
    ``render_options_tag`` so CLI/MCP/web all key identically."""
    from .output_cache import render_options_tag

    return render_options_tag(
        args.format,
        theme_mode,
        ref,
        build,
        getattr(args, "original_path", None),
        view=view,
    )


def _theme_mode(args: argparse.Namespace) -> ThemeMode:
    """The render theme_mode: html always 'auto' (its viewer toggles live), svg
    honours --theme."""
    return cast("ThemeMode", "auto" if args.format == "html" else args.theme)


def _render_build_kw(
    build: BuildOptions, theme_mode: ThemeMode, ref: str | None
) -> dict[str, object]:
    """The ``render_body`` build kwargs (library roots, load mode, theme, title
    ref). The actual build/import happens inside ``cached_render``
    on a miss — a cache hit never reaches it."""
    return {**build.build_kwargs(), "theme_mode": theme_mode, "ref": ref}


def _build_render_body(
    args: argparse.Namespace,
    input_path: Path,
    options: str,
    build: BuildOptions,
    theme_mode: ThemeMode,
    ref: str | None,
    run: RunProblems,
    view: RenderView,
) -> CachedBody | None:
    """Build the ``view`` render body. ``--no-cache`` with ``-o`` builds it and nothing
    else: the output file is the only thing written (no cache entry, no staging
    folder). Otherwise the shared cached core builds it and refreshes the slot."""
    kw = _render_build_kw(build, theme_mode, ref)
    if args.original_path is not None:
        kw["original_path"] = args.original_path
    if args.no_cache and args.output:
        from .output_cache import CachedBody
        from .render.body import render_body_with_name

        built = render_body_with_name(
            input_path,
            fmt=args.format,
            run_settings=run.settings,
            view=view,
            **kw,  # type: ignore[arg-type]
        )
        return None if built is None else CachedBody(built.body, built.problems, False)
    from .output_cache import cached_render

    return cached_render(
        input_path,
        fmt=args.format,
        options=options,
        version=__version__,
        roots=build.library_roots(),
        return_cached=False,
        run_settings=run.settings,
        view=view,
        **kw,
    )


def _view_output(out: Path, view: RenderView, both: bool) -> Path:
    """Where the ``view`` picture goes for ``-o out``: ``out`` itself, or, when
    both pictures are drawn, ``out`` with the view before the extension
    (``X.svg`` -> ``X.front-panel.svg``)."""
    return out.with_name(f"{out.stem}.{view.value}{out.suffix}") if both else out


def _write_stdout(body: str) -> int:
    """``-o -``: the body alone on stdout as UTF-8 (the encoding every ``-o FILE``
    is written in), whatever the terminal's own encoding is."""
    sys.stdout.flush()
    sys.stdout.buffer.write(body.encode("utf-8"))
    sys.stdout.buffer.flush()
    return 0


def _emit_render(
    args: argparse.Namespace,
    input_path: Path,
    body: str,
    build: BuildOptions,
    view: RenderView,
    both: bool,
) -> int:
    """Deliver a render body: to ``-o`` if given; otherwise the render lives in
    the cache slot (always written by the caller) and we report its path — every
    render warms the cache, ``-o`` is the switch that also writes a file."""
    if args.output == "-":
        return _write_stdout(body)
    if args.output:
        out = _view_output(Path(args.output), view, both)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(body, encoding="utf-8")
        print(f"Rendered {out}")
        return 0
    from .output_cache import render_slot

    stem = input_path.stem.replace("_BDHb", "")
    slot = render_slot(input_path, args.format, build.library_roots(), view)
    print(f"Rendered {stem} → cached ({slot}). Pass -o FILE to write a file.")
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    """Handle the render command — faithful, graph-driven block-diagram SVG and/or
    front-panel SVG of a VI (a ``.ctl`` has only its front panel), or
    (``--format html``) a self-contained single-file viewer page. A cached output
    for unchanged inputs is reused verbatim, skipping the build."""
    found = _input_path(args, args.input_path)
    if isinstance(found, int):
        return found
    input_path = found
    usage = input_usage_error(input_path, RENDER_INPUTS)
    if usage is not None:
        return usage

    if args.original_path is not None and (
        input_path.is_dir() or input_path.suffix.lower() == ".ctl"
    ):
        print("Error: --original-path applies to one VI", file=sys.stderr)
        return 2
    if input_path.is_dir():
        return _cmd_render_dir(args, input_path)
    if is_control(input_path) and args.view == RenderView.BLOCK_DIAGRAM.value:
        print(
            f"Error: {input_path.name} is a control, which has only a front panel "
            "(use --view front-panel)",
            file=sys.stderr,
        )
        return 2

    theme_mode = _theme_mode(args)
    build = _build_options(args)
    run = command_run(args, args.original_path or input_path)
    views = views_for(input_path, args.view, args.format)
    for view in views:
        code = _render_one_view(
            args, input_path, view, len(views) > 1, theme_mode, build, run
        )
        if code is not None:
            return code
    return finish(run)


def _render_one_view(
    args: argparse.Namespace,
    input_path: Path,
    view: RenderView,
    both: bool,
    theme_mode: ThemeMode,
    build: BuildOptions,
    run: RunProblems,
) -> int | None:
    """Render and deliver one picture of ``input_path``. None when it was
    delivered, else the exit code of the run that ended here."""
    options = _render_options_tag(args, theme_mode, args.ref, build, view)

    # Fast path: a fresh cached render is served here before ANY miss-path setup.
    # cached_render(return_cached=True) would also skip the heavy render import on a
    # hit (its lookup precedes the lazy import), so what this outer path uniquely
    # saves on a hit is the CLI's own setup (_render_build_kw). That matters
    # for a short-lived CLI; MCP/web (warm processes) skip this and call the wrapper
    # directly. --no-cache skips this read (forcing a rebuild) but the rebuild below
    # still refreshes the slot.
    if not args.no_cache:
        from .output_cache import lookup_render, render_problems

        roots = build.library_roots()
        cached = lookup_render(
            input_path,
            args.format,
            options,
            __version__,
            roots,
            build.project_store,
            view=view,
        )
        if cached is not None:
            run.take(
                render_problems(input_path, args.format, roots, view), announce=True
            )
            return _emit_render(args, input_path, cached, build, view, both) or None

    # Miss (or --no-cache): build + store via the shared core. return_cached=False
    # because we already did the one read above (or were told to skip it) — no
    # double-check. The build refreshes the slot, except --no-cache with -o.
    try:
        built = _build_render_body(
            args, input_path, options, build, theme_mode, args.ref, run, view
        )
    except Exception as e:
        return stop_on(run, input_path, ProblemStage.RENDER, e)
    if built is None:
        return stop_on(run, input_path, ProblemStage.RENDER, declined(input_path))
    run.take(built.problems, announce=False)
    return _emit_render(args, input_path, built.body, build, view, both) or None


# The file kinds ``lvkit render`` draws: a VI's block diagram, a control's front panel.
_RENDERABLE = (*VI_EXTENSIONS, ".ctl")


def _cmd_render_dir(args: argparse.Namespace, root: Path) -> int:
    """Render every ``.vi`` and ``.ctl`` under ``root`` into the cache (a 'warm'
    pass in one process — the ~250 ms import is paid once, not once per file).
    Already-fresh slots are skipped. With -o, also export a mirrored HTML/SVG tree
    there: ``Foo.vi`` -> ``Foo.svg``, ``Foo.ctl`` -> ``Foo.ctl.svg`` (so a VI and a
    control sharing a stem don't collide); with ``--view both`` a VI writes
    ``Foo.block-diagram.svg`` and ``Foo.front-panel.svg``."""
    from .output_cache import lookup_render, render_problems

    vis = sorted(
        p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in _RENDERABLE
    )
    if not vis:
        print(f"No .vi or .ctl files under {root}")
        return 0
    theme_mode = _theme_mode(args)
    roots = _parse_library_roots(args)  # once for the whole batch
    ext = "html" if args.format == "html" else "svg"
    outdir = Path(args.output) if args.output else None

    run = command_run(args, root)
    rendered = fresh = failed = 0
    for vi in vis:
        views = views_for(vi, args.view, args.format)
        build = _build_options(args, roots=roots)
        for view in views:
            body: str | None = None
            # no per-VI ref in batch
            options = _render_options_tag(args, theme_mode, None, build, view)
            if not args.no_cache:
                lib_roots = build.library_roots()
                body = lookup_render(
                    vi,
                    args.format,
                    options,
                    __version__,
                    lib_roots,
                    build.project_store,
                    view=view,
                )
                if body is not None:
                    run.take(
                        render_problems(vi, args.format, lib_roots, view),
                        announce=True,
                    )
            if body is not None:
                fresh += 1
            else:
                # Own lookup already done above → return_cached=False (no re-read);
                # cached_render builds + refreshes the slot.
                try:
                    built = _build_render_body(
                        args, vi, options, build, theme_mode, None, run, view
                    )
                    body = None if built is None else built.body
                    if built is not None:
                        run.take(built.problems, announce=False)
                except Exception as e:
                    # Batch keeps going on a single VI's failure, but never
                    # silently: the problem is announced as it is found.
                    run.fail(vi, ProblemStage.RENDER, e, may_stop=True)
                    body = None
                else:
                    if built is None:
                        run.fail(vi, ProblemStage.RENDER, declined(vi), may_stop=True)
                if body is None:
                    failed += 1
                    continue
                rendered += 1
            if outdir is not None:
                dest = _dir_output(
                    outdir, vi.relative_to(root), view, len(views) > 1, ext
                )
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(body, encoding="utf-8")

    where = f" → {outdir}" if outdir is not None else " → cached"
    tail = f", {failed} failed" if failed else ""
    print(f"{len(vis)} files — {rendered} rendered, {fresh} already fresh{tail}{where}")
    return finish(run, failed > 0 and rendered == 0 and fresh == 0)


def _dir_output(
    outdir: Path, rel: Path, view: RenderView, both: bool, ext: str
) -> Path:
    """Where the ``view`` picture of the file ``rel`` (relative to the rendered
    folder) goes in the exported tree: ``Foo.vi`` -> ``Foo.svg``, ``Foo.ctl`` ->
    ``Foo.ctl.svg`` (so a VI and a control sharing a stem don't collide), and
    ``Foo.block-diagram.svg`` / ``Foo.front-panel.svg`` when both pictures of a VI
    are drawn."""
    if is_control(rel):
        return outdir / rel.with_name(f"{rel.name}.{ext}")
    name = f"{rel.stem}.{view.value}.{ext}" if both else f"{rel.stem}.{ext}"
    return outdir / rel.with_name(name)


def _diff_options_tag(
    args: argparse.Namespace, fmt: str, verbose: bool, build: BuildOptions
) -> str:
    """The diff output-cache options key from CLI args — delegates to the shared
    ``diff_options_tag`` so CLI/MCP/web all key identically."""
    from .output_cache import diff_options_tag

    return diff_options_tag(
        fmt,
        verbose,
        args.before_ref,
        args.after_ref,
        build,
        args.before_original_path,
        args.after_original_path,
    )


def _diff_build_kw(
    args: argparse.Namespace, build: BuildOptions, verbose: bool
) -> dict[str, object]:
    """The ``diff_vi_files`` build kwargs from CLI args. The actual build/import
    happens inside ``cached_diff`` on a miss — a cache hit never reaches it."""
    return {
        **build.build_kwargs(),
        "verbose": verbose,
        "before_ref": args.before_ref,
        "after_ref": args.after_ref,
        "before_original": args.before_original_path,
        "after_original": args.after_original_path,
    }


def _emit_diff(
    args: argparse.Namespace, path_a: Path, path_b: Path, fmt: str, body: str
) -> int:
    """Deliver a diff body per format: print (text), -o-or-stdout (json), or
    write+optionally-open (html)."""
    if fmt == "text":
        print(body if body else "No changes detected.")
        if sys.stdout.isatty():
            print(
                "\nTip: lvkit diff … --format html --open  for a "
                "visual, navigable diff."
            )
        return 0
    if args.output == "-":
        return _write_stdout(body)
    if fmt == "json":
        if args.output:
            Path(args.output).write_text(body, encoding="utf-8")
        else:
            print(body)
        return 0
    # html
    out = (
        Path(args.output)
        if args.output
        else Path("outputs/vi-diff") / f"{path_a.stem}__{path_b.stem}.html"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(body, encoding="utf-8")
    print(f"Wrote {out}")
    if args.open:
        webbrowser.open(out.resolve().as_uri())
    return 0


def cmd_diff(args: argparse.Namespace) -> int:
    """Handle the diff command — compare two VI versions.

    Output is picked with ``--format {text,json,html}`` (the lvkit house
    convention — one flag for mutually-exclusive output projections, never a
    boolean per format). ``-v/--verbose`` (and its back-compat alias
    ``--long``) is the orthogonal DETAIL axis: both tiers of ``text`` project
    the SAME UID-keyed ``diff_uid`` ChangeMap (see ``format_diff``) that also
    backs ``--format json``/``html`` — ``--verbose`` only adds depth, never a
    different set of changes. A cached output for the same two VI versions is
    reused verbatim, skipping the load.
    """
    found_a = _input_path(args, args.vi_a)
    found_b = _input_path(args, args.vi_b)
    if isinstance(found_a, int):
        return found_a
    if isinstance(found_b, int):
        return found_b
    path_a, path_b = found_a, found_b
    for p in (path_a, path_b):
        usage = input_usage_error(p, DIFF_INPUTS)
        if usage is not None:
            return usage
    if is_control(path_a) != is_control(path_b):
        print(
            "Error: cannot diff a control against a VI: "
            f"{path_a.name} and {path_b.name}",
            file=sys.stderr,
        )
        return EXIT_USAGE

    fmt = args.format or ("html" if args.open else "text")
    if args.open and args.format in ("text", "json"):
        print("Error: --open requires --format html", file=sys.stderr)
        return 2
    verbose = bool(args.verbose or args.long)
    build = _build_options(args)
    options = _diff_options_tag(args, fmt, verbose, build)

    # Fast path: a cached diff is served before any miss-path setup (see cmd_render
    # — the unique saving on a hit is _diff_build_kw, not the
    # heavy import, which cached_diff also defers). path_a is BEFORE, path_b AFTER.
    run = command_run(args, args.after_original_path or path_b)
    if not args.no_cache:
        from .output_cache import diff_problems, lookup_diff

        roots = build.library_roots()
        cached = lookup_diff(
            path_a, path_b, fmt, options, __version__, roots, build.project_store
        )
        if cached is not None:
            run.take(diff_problems(path_a, path_b, fmt, roots), announce=True)
            return _emit_diff(args, path_a, path_b, fmt, cached) or finish(run)

    # Miss (or --no-cache): build + store via the shared core. return_cached=False
    # because the read above already happened (or was skipped) — no double-check.
    from .output_cache import cached_diff

    try:
        built = cached_diff(
            path_a,
            path_b,
            fmt=fmt,
            options=options,
            version=__version__,
            roots=build.library_roots(),
            return_cached=False,
            run_settings=run.settings,
            **_diff_build_kw(args, build, verbose),
        )
    except Exception as e:  # same catch as cmd_render — one shared cached_* call
        return stop_on(run, path_a, ProblemStage.DIFF, e)
    if built is None:
        return stop_on(run, path_b, ProblemStage.DIFF, declined(path_b))
    run.take(built.problems, announce=False)
    return _emit_diff(args, path_a, path_b, fmt, built.body) or finish(run)


def cmd_generate(args: argparse.Namespace) -> int:
    """Handle the generate command - AST-based Python generation."""
    from .codegen.fstring_quotes import warn_python_311_fstrings
    from .conversion_gap import ConversionGap
    from .long_paths import extended_length
    from .module_layout import ModuleCollisionError
    from .pipeline import generate_python

    found = _input_path(args, args.input_path)
    if isinstance(found, int):
        return found
    input_path = found

    usage = input_usage_error(input_path, GENERATE_INPUTS)
    if usage is not None:
        return usage

    run = command_run(args, input_path)
    try:
        roots = _parse_library_roots(args)
        vilib_root, userlib_root, instrlib_root, search_path = roots
        result = generate_python(
            input_path,
            args.output,
            mode=_resolve_load_mode(args, LoadMode.FULL),
            vilib_root=vilib_root,
            userlib_root=userlib_root,
            instrlib_root=instrlib_root,
            search_path=search_path,
            run=run,
            panel=args.panel,
            source_map=args.source_map,
        )
        warn_python_311_fstrings(extended_length(Path(args.output)))
        return finish(run, result["stopped"])

    except (ModuleCollisionError, ConversionGap) as e:
        # A collision stops the package; a gap found while loading the graph
        # (two files that a call could mean) belongs to no node to raise in.
        return stop_on(
            run, input_path, ProblemStage.GENERATE, e, ProblemKind.UNWRITABLE
        )
    except Exception as e:
        return stop_on(run, input_path, ProblemStage.GENERATE, e)


def cmd_verify(args: argparse.Namespace) -> int:
    """Check a migration against a versioned JSON manifest."""
    from dataclasses import asdict

    from pydantic import ValidationError

    from .run_report import EXIT_COMPLETE, EXIT_PARTIAL, EXIT_STOPPED
    from .verification import VerificationStatus, verify
    from .verification_manifest import VerificationManifest

    try:
        manifest = VerificationManifest.model_validate_json(args.manifest.read_bytes())
    except (OSError, ValidationError) as err:
        print(f"verify: {err}", file=sys.stderr)
        return EXIT_USAGE
    folders = _parse_library_roots(args)
    results = verify(
        manifest,
        args.manifest.resolve().parent,
        build=BuildOptions(
            vilib_root=folders.vilib,
            userlib_root=folders.userlib,
            instrlib_root=folders.instrlib,
            search_path=folders.search_path,
            project_store=project_store_for_args(args),
        ),
        mode=_resolve_load_mode(args, LoadMode.FULL),
        run_python=args.run_python,
    )
    print(json.dumps({"checks": [asdict(result) for result in results]}, indent=2))
    if any(result.status is VerificationStatus.FAILED for result in results):
        return EXIT_STOPPED
    if any(result.status is VerificationStatus.SKIPPED for result in results):
        return EXIT_PARTIAL
    return EXIT_COMPLETE


def cmd_unresolved(args: argparse.Namespace) -> int:
    """Handle the unresolved command — batch-list every resolution gap."""
    import json

    from .conversion_gap import ConversionGap
    from .module_layout import ModuleCollisionError
    from .unresolved import collect_unresolved, format_unresolved_report

    found = _input_path(args, args.input_path)
    if isinstance(found, int):
        return found
    input_path = found
    usage = input_usage_error(input_path, GENERATE_INPUTS)
    if usage is not None:
        return usage

    run = command_run(args, input_path)
    try:
        roots = _parse_library_roots(args)
        vilib_root, userlib_root, instrlib_root, search_path = roots
        items = collect_unresolved(
            input_path,
            mode=_resolve_load_mode(args, LoadMode.FULL),
            vilib_root=vilib_root,
            userlib_root=userlib_root,
            instrlib_root=instrlib_root,
            search_path=search_path,
            run=run,
        )
    except (ModuleCollisionError, ConversionGap) as e:
        return stop_on(
            run, input_path, ProblemStage.GENERATE, e, ProblemKind.UNWRITABLE
        )
    except Exception as e:
        return stop_on(run, input_path, ProblemStage.GENERATE, e)

    if args.format == "json":
        print(
            json.dumps(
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
                    ],
                    **run.report().to_json(),
                },
                indent=2,
            )
        )
    else:
        print(format_unresolved_report(items, input_path.name))
    return finish(run)


def cmd_docs(args: argparse.Namespace) -> int:
    """Handle the docs command - generate HTML documentation."""
    from .docs.generate import NothingDocumentedError, generate_documents

    found = _input_path(args, args.input_path)
    if isinstance(found, int):
        return found
    input_path = found

    usage = input_usage_error(input_path, DOCS_INPUTS)
    if usage is not None:
        return usage

    run = command_run(args, input_path)
    try:
        roots = _parse_library_roots(args)
        vilib_root, userlib_root, instrlib_root, search_path = roots
        result = generate_documents(
            library_path=str(input_path),
            output_dir=args.output_dir,
            mode=_resolve_load_mode(args, LoadMode.FULL),
            vilib_root=vilib_root,
            userlib_root=userlib_root,
            instrlib_root=instrlib_root,
            search_path=search_path,
            run=run,
        )
        print("\n" + result)
        return finish(run)

    except NothingDocumentedError as e:
        return stop_on(
            run, input_path, ProblemStage.DOCUMENT, e, ProblemKind.UNWRITABLE
        )
    except Exception as e:
        return stop_on(run, input_path, ProblemStage.DOCUMENT, e)


def cmd_visualize(args: argparse.Namespace) -> int:
    """Handle the visualize command — interactive graph in browser."""
    found = _input_path(args, args.input_path)
    if isinstance(found, int):
        return found
    input_path = found
    usage = input_usage_error(input_path, VISUALIZE_INPUTS)
    if usage is not None:
        return usage

    run = command_run(args, input_path)
    graph = run.new_graph()
    _configure_library_roots(graph, args)
    vmode = _resolve_load_mode(args, LoadMode.FULL)

    suffix = input_path.suffix.lower()
    vi_key: str | None = None
    try:
        if suffix == ".lvclass":
            graph.load_lvclass(str(input_path), vmode)
        elif suffix == ".lvlib":
            graph.load_lvlib(str(input_path), vmode)
        elif input_path.is_dir():
            graph.load_directory(str(input_path), vmode)
        else:
            vi_key = graph.load_vi(str(input_path), vmode)
    except Exception as e:
        return stop_on(run, input_path, ProblemStage.VISUALIZE, e)

    # Every command that parses warms the index (best-effort).
    from .index.build import warm_all_loaded

    warm_all_loaded(graph)

    output = Path(args.output)

    try:
        import pyvis  # type: ignore[import-untyped]  # noqa: F401
    except ImportError:
        return stop_on(
            run,
            input_path,
            ProblemStage.VISUALIZE,
            ImportError("pyvis is not installed; run: pip install pyvis"),
            ProblemKind.ENVIRONMENT,
        )
    if args.mode == "deps":
        _visualize_deps(graph, output)
    else:
        # A class, library or folder names no one VI: its first loaded one.
        drawn = vi_key or next(iter(graph.list_vis()), None)
        if drawn is None:
            return stop_on(
                run,
                input_path,
                ProblemStage.VISUALIZE,
                ValueError("no VI was loaded, so there is no dataflow to draw"),
                ProblemKind.UNWRITABLE,
            )
        _visualize_dataflow(graph, drawn, output)

    print(f"Graph saved to {args.output}")

    if args.open:
        webbrowser.open(Path(args.output).resolve().as_uri())

    return finish(run)


_GRAPH_OPTIONS = """
{
  "physics": {
    "barnesHut": {
      "gravitationalConstant": -8000,
      "centralGravity": 0.1,
      "springLength": 200,
      "springConstant": 0.04,
      "damping": 0.3
    }
  },
  "edges": {
    "arrows": {
      "to": {"enabled": true, "scaleFactor": 1.0, "type": "arrow"}
    },
    "color": {"color": "#555", "highlight": "#000"},
    "width": 2,
    "smooth": {"type": "curvedCW", "roundness": 0.15}
  },
  "nodes": {
    "font": {"size": 14, "face": "arial", "bold": {"face": "arial"}},
    "borderWidth": 2,
    "shadow": true
  },
  "interaction": {
    "hover": true,
    "tooltipDelay": 100
  }
}
"""

# The page shows text stored in the VI (names, constant values, case selector
# values), so that text is only ever put into it with textContent. pyvis gets a
# node's or edge's text as ``details``, never as its ``title``: one title that
# contains "href" makes pyvis's page show every node's title as HTML.
_PROPERTIES_PANEL = """
<div id="props" style="position:fixed;top:10px;left:10px;width:320px;
     background:white;border:1px solid #ccc;padding:12px;
     border-radius:8px;font-family:monospace;font-size:12px;
     z-index:1000;box-shadow:0 2px 8px rgba(0,0,0,0.15);
     max-height:80vh;overflow-y:auto">
  <b style="font-size:14px">Properties</b>
  <div id="propContent" style="margin-top:8px;color:#666;
       white-space:pre-wrap;overflow-wrap:anywhere">Click a node to see details</div>
</div>
<script>
  function plainText(tag, text) {
    var element = document.createElement(tag);
    element.textContent = text;
    return element;
  }
  var content = document.getElementById("propContent");
  var clickHint = content.textContent;
  [nodes, edges].forEach(function(items) {
    items.update(items.get().filter(function(item) {
      return item.details;
    }).map(function(item) {
      var hoverBox = plainText("div", item.details);
      hoverBox.style.whiteSpace = "pre-wrap";
      return {id: item.id, title: hoverBox};
    }));
  });
  network.on("click", function(params) {
    if (params.nodes.length > 0) {
      var node = nodes.get(params.nodes[0]);
      content.replaceChildren(
        plainText("b", node.label), "\\n\\n", plainText("span", node.details));
    } else {
      content.textContent = clickHint;
    }
  });
</script>
"""


def _build_legend(mode: str) -> str:
    """Build legend HTML for the graph."""
    if mode == "deps":
        return """
        <div style="position:fixed;top:10px;right:10px;background:white;
             border:1px solid #ccc;padding:12px;border-radius:8px;
             font-family:monospace;font-size:13px;z-index:1000;
             box-shadow:0 2px 8px rgba(0,0,0,0.15)">
          <b style="font-size:14px">Dependency Graph</b><br><br>
          <span style="color:#4CAF50">■</span> VI<br>
          <span style="color:#FF9800">■</span> Library<br>
          <span style="color:#2196F3">■</span> Class<br>
          <span style="color:#9C27B0">■</span> Typedef<br>
          <span style="color:#999">■</span> Stub (missing)<br>
          <br><span style="color:#888">→ depends on</span>
        </div>
        """
    return """
    <div style="position:fixed;top:10px;right:10px;background:white;
         border:1px solid #ccc;padding:12px;border-radius:8px;
         font-family:monospace;font-size:13px;z-index:1000;
         box-shadow:0 2px 8px rgba(0,0,0,0.15)">
      <b style="font-size:14px">Dataflow Graph</b><br><br>
      <span style="color:#4CAF50">■</span> SubVI call<br>
      <span style="color:#2196F3">■</span> Primitive operation<br>
      <span style="color:#FF9800">◆</span> Structure (case/loop)<br>
      <span style="color:#9C27B0">●</span> Constant<br>
      <br><span style="color:#888">→ data flow</span>
    </div>
    """


def _inject_extras(output: Path, mode: str) -> None:
    """Inject legend and properties panel into generated HTML."""
    html = output.read_text(encoding="utf-8")
    extras = _build_legend(mode) + _PROPERTIES_PANEL
    html = html.replace("</body>", extras + "</body>")
    output.write_text(html, encoding="utf-8")


def _visualize_dataflow(
    graph: InMemoryVIGraph,
    vi_key: str,
    output: Path,
) -> None:
    """Visualize the dataflow graph of the VI ``vi_key``."""
    from pyvis.network import Network  # type: ignore[import-untyped]

    # local: light startup
    from .graph.models import StructureNode
    from .graph.op_walk import _terminal_display_name
    from .graph.timed_structure import data_node_title, timed_owners

    net = Network(
        height="800px",
        width="100%",
        directed=True,
        notebook=False,
    )
    net.set_options(_GRAPH_OPTIONS)

    node_styles = {
        "vi": {"color": "#4CAF50", "shape": "box"},
        "primitive": {"color": "#2196F3", "shape": "box"},
        "structure": {"color": "#FF9800", "shape": "diamond"},
        "constant": {"color": "#9C27B0", "shape": "ellipse"},
    }

    drawn = graph.iter_nodes(vi_key)
    owners = timed_owners(drawn)
    for gnode in drawn:
        # A Disable structure's own ``kind`` says which disable structure it is.
        kind = "structure" if isinstance(gnode, StructureNode) else gnode.kind
        style = node_styles.get(kind, {"color": "#666", "shape": "box"})
        owner = owners.get(gnode.id)
        role = owner.role if owner is not None else None
        name = data_node_title(role, gnode.label) or gnode.name
        # No ``group``: pyvis leaves out the colour of a node that has one.
        net.add_node(
            gnode.id,
            label=_dataflow_label(gnode, kind, name),
            color=style["color"],
            shape=style["shape"],
            details=_dataflow_tooltip(gnode, kind, name),
        )

    drawn_ids = {gnode.id for gnode in drawn}
    terminal_names = {
        t.id: _terminal_display_name(t) for gnode in drawn for t in gnode.terminals
    }
    for gnode in drawn:
        for _, dest, _, data in graph._graph.out_edges(
            gnode.id,
            data=True,
            keys=True,
        ):
            if dest not in drawn_ids:
                continue
            src_end = data.get("source")
            dst_end = data.get("dest")
            details = ""
            if src_end and dst_end:
                sn = terminal_names.get(src_end.terminal_id) or ""
                dn = terminal_names.get(dst_end.terminal_id) or ""
                if sn or dn:
                    details = f"{sn} → {dn}"
            net.add_edge(gnode.id, dest, details=details)

    output.parent.mkdir(parents=True, exist_ok=True)
    net.save_graph(str(output))
    _inject_extras(output, "dataflow")


def _visualize_deps(
    graph: InMemoryVIGraph,
    output: Path,
) -> None:
    """Visualize the dependency graph across VIs."""
    from pyvis.network import Network  # type: ignore[import-untyped]

    net = Network(
        height="800px",
        width="100%",
        directed=True,
        notebook=False,
    )
    net.set_options(_GRAPH_OPTIONS)

    from .graph.node_kinds import NodeType, node_type_of  # local: light startup

    dep = graph._dep_graph

    for node_id in dep.nodes:
        attrs = dep.nodes[node_id]
        node_type = node_type_of(attrs)
        is_stub = graph.is_stub(node_id)

        colors = {
            NodeType.VI: "#4CAF50",
            NodeType.LIBRARY: "#FF9800",
            NodeType.CLASS: "#2196F3",
            NodeType.TYPEDEF: "#9C27B0",
        }
        color = "#999" if is_stub else colors.get(node_type, "#666")

        label = node_id.split(":")[-1] if ":" in node_id else node_id
        tooltip = f"{node_type}: {node_id}"
        if is_stub:
            tooltip += "\n(missing/stub)"
        fields = attrs.get("fields")
        if fields:
            tooltip += f"\nFields: {len(fields)}"
            for i, f in enumerate(fields):
                tooltip += f"\n  [{i}] {f.name}"

        net.add_node(
            node_id,
            label=label,
            color=color,
            shape="box",
            details=tooltip,
            borderWidth=1 if is_stub else 2,
            font={"color": "#999"} if is_stub else {},
        )

    for src, dest in dep.edges:
        net.add_edge(src, dest)

    output.parent.mkdir(parents=True, exist_ok=True)
    net.save_graph(str(output))
    _inject_extras(output, "deps")


def _dataflow_label(gnode, kind: str, name: str | None) -> str:
    """Build readable label for a dataflow node called ``name``."""
    if kind == "constant":
        val = getattr(gnode, "value", "")
        return f"{val}" if val is not None else "const"
    if kind == "structure":
        # local: light startup
        from .graph.describe import frame_count, structure_display_name
        from .graph.operations import structure_frames

        word = structure_display_name(gnode)
        frames = structure_frames(gnode)
        return f"{word} [{frame_count(len(frames))}]" if frames else word
    return strip_vi_extension(name or "") or "?"


def _dataflow_tooltip(gnode, kind: str, name: str | None) -> str:
    """Build detailed tooltip for a dataflow node called ``name``, as
    plain text."""
    # local: light startup
    from .graph.models import DisableStructureNode
    from .graph.op_walk import _terminal_display_name

    disable = isinstance(gnode, DisableStructureNode)
    word = gnode.kind.structure_name if disable else kind
    uid = gnode.id.split("::")[-1]
    lines = [f"{word}: {name or uid}", f"ID: {gnode.id}"]

    prim_id = getattr(gnode, "prim_id", None)
    if prim_id:
        lines.append(f"primResID: {prim_id}")

    node_type = getattr(gnode, "node_type", None)
    if node_type:
        lines.append(f"XML class: {node_type}")

    terminals = getattr(gnode, "terminals", [])
    inputs = [t for t in terminals if t.direction == "input"]
    outputs = [t for t in terminals if t.direction == "output"]

    if inputs:
        lines.append("")
        lines.append("Inputs:")
        for t in inputs:
            tname = _terminal_display_name(t) or f"idx{t.index}"
            ttype = t.lv_type.type_descriptor() if t.lv_type else "Any"
            lines.append(f"  [{t.index}] {tname}: {ttype}")

    if outputs:
        lines.append("")
        lines.append("Outputs:")
        for t in outputs:
            tname = _terminal_display_name(t) or f"idx{t.index}"
            ttype = t.lv_type.type_descriptor() if t.lv_type else "Any"
            lines.append(f"  [{t.index}] {tname}: {ttype}")

    if kind == "constant":
        val = getattr(gnode, "value", None)
        raw = getattr(gnode, "raw_value", None)
        lv_type = getattr(gnode, "lv_type", None)
        lines.append("")
        lines.append(f"Value: {val}")
        if raw:
            lines.append(f"Raw: {raw}")
        if lv_type:
            lines.append(f"Type: {lv_type.type_descriptor()}")

    if kind == "structure":
        # local: light startup
        from .graph.diff_frames import frame_active_text, frame_display
        from .graph.operations import structure_frames

        frames = structure_frames(gnode)
        if frames:
            lines.append("")
            lines.append("Frames:")
            for f in frames:
                active = frame_active_text(f, gnode)
                suffix = f" ({active})" if active else ""
                lines.append(f"  {frame_display(f, gnode)}{suffix}")

    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
