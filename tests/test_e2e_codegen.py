"""End-to-end tests for the full VI → graph → codegen pipeline.

Tests load real VI files, build the graph, generate Python via
build_module(), and verify the output is syntactically valid and
contains expected patterns. These tests catch regressions in the
complete pipeline that unit tests miss.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

from lvkit.codegen.builder import build_module
from lvkit.codegen.type_module import build_type_module
from lvkit.graph import InMemoryVIGraph
from lvkit.graph.loading import LoadMode
from lvkit.graph.models import InPlaceNode
from lvkit.pipeline import create_import_resolver
from tests.corpus_graphs import OPENG_USERLIB
from tests.helpers import exec_generated, exec_module, vi_key
from tests.samples import SAMPLES_ROOT

_GENERATE_SCRIPT = (
    Path(__file__).resolve().parent.parent / "scripts" / "generate_python.py"
)

GET_SETTINGS_PATH_VI = SAMPLES_ROOT.joinpath(
    "JKI-VI-Tester/source/User Interfaces/"
    "Graphical Test Runner/Graphical Test Runner Support/"
    "Get Settings Path.vi"
)
TESTCASE_DIR = SAMPLES_ROOT.joinpath("JKI-VI-Tester/source/Classes/TestCase")
DCAF_CONFIG_DIR = SAMPLES_ROOT.joinpath(
    "DCAF-DAQModule/source/module/configuration"
)  # noqa: E501
DELETE_LINE_VI = DCAF_CONFIG_DIR / "Delete Line.vi"
TESTRESULT_DIR = SAMPLES_ROOT.joinpath("JKI-VI-Tester/source/Classes/TestResult")
GET_TESTS_RUN_VI = TESTRESULT_DIR / "GetTestsRun.vi"
TESTRESULT_INIT_VI = TESTRESULT_DIR / "TestResult_Init.vi"
OPENG_COMPARISON_DIR = SAMPLES_ROOT.joinpath(
    "OpenG/extracted/File Group 0/user.lib/_OpenG.lib/comparison/"
    "comparison.llb"
)
U16_CHANGED_VI = OPENG_COMPARISON_DIR / "U16 Changed__ogtk.vi"
OPENG_ARRAY_DIR = SAMPLES_ROOT.joinpath(
    "OpenG/extracted/File Group 0/user.lib/_OpenG.lib/array/"
    "array.llb"
)
SEARCH_1D_I32_VI = OPENG_ARRAY_DIR / "Search 1D Array (I32)__ogtk.vi"
SORT_1D_I32_VI = OPENG_ARRAY_DIR / "Sort 1D Array (I32)__ogtk.vi"
OPENG_STRING_DIR = SAMPLES_ROOT.joinpath(
    "OpenG/extracted/File Group 0/user.lib/_OpenG.lib/string/"
    "string.llb"
)
TRIM_WHITESPACE_VI = OPENG_STRING_DIR / "Trim Whitespace (String)__ogtk.vi"


def _skip_if_missing(*paths: Path) -> None:
    for p in paths:
        if not p.exists():
            pytest.skip(f"Sample VI not available: {p}")


# ── Helpers ──────────────────────────────────────────────────


def assert_valid_python(code: str, vi_name: str) -> None:
    """Assert code is syntactically valid Python."""
    try:
        ast.parse(code)
    except SyntaxError as e:
        pytest.fail(f"{vi_name}: syntax error at line {e.lineno}: {e.msg}")


def assert_no_garbage(code: str, vi_name: str) -> None:
    """Assert no unresolved placeholders in output."""
    assert "_UNRESOLVED" not in code, f"{vi_name}: has _UNRESOLVED"
    assert "out_-1" not in code, f"{vi_name}: has out_-1"
    assert "None.write" not in code, f"{vi_name}: has None.write"
    assert "None.read" not in code, f"{vi_name}: has None.read"


def _generate(graph: InMemoryVIGraph, vi_name: str) -> str:
    """Generate Python code for a VI via the full pipeline."""
    vi_name = vi_key(graph, vi_name)
    ctx = graph.get_vi_context(vi_name)
    return build_module(ctx, vi_name, graph=graph)


# ── Fixtures ─────────────────────────────────────────────────


@pytest.fixture(scope="module")
def get_settings_path_graph() -> InMemoryVIGraph:
    _skip_if_missing(GET_SETTINGS_PATH_VI)
    g = InMemoryVIGraph()
    g.set_library_roots(userlib_root=OPENG_USERLIB)
    g.load_vi(str(GET_SETTINGS_PATH_VI))
    return g


@pytest.fixture(scope="module")
def testcase_graph() -> InMemoryVIGraph:
    _skip_if_missing(TESTCASE_DIR)
    g = InMemoryVIGraph()
    g.set_library_roots(userlib_root=OPENG_USERLIB)
    for vi_path in sorted(TESTCASE_DIR.glob("*.vi")):
        g.load_vi(str(vi_path))
    return g


# ── Get Settings Path ───────────────────────────────────────


class TestGetSettingsPath:
    """E2E: Get Settings Path.vi — SubVI deps, enum constants, Path ops."""

    VI_NAME = "GraphicalTestRunner.lvlib:Get Settings Path.vi"

    def test_valid_python(self, get_settings_path_graph):
        code = _generate(get_settings_path_graph, self.VI_NAME)
        assert_valid_python(code, self.VI_NAME)

    def test_no_garbage(self, get_settings_path_graph):
        code = _generate(get_settings_path_graph, self.VI_NAME)
        assert_no_garbage(code, self.VI_NAME)

    def test_calls_get_system_directory(self, get_settings_path_graph):
        code = _generate(get_settings_path_graph, self.VI_NAME)
        assert "get_system_directory" in code

    def test_enum_constant(self, get_settings_path_graph):
        code = _generate(get_settings_path_graph, self.VI_NAME)
        assert "SystemDirectoryType.PUBLIC_APP_DATA" in code

    def test_enum_import(self, get_settings_path_graph):
        code = _generate(get_settings_path_graph, self.VI_NAME)
        assert "import SystemDirectoryType" in code

    def test_result_class(self, get_settings_path_graph):
        code = _generate(get_settings_path_graph, self.VI_NAME)
        assert "GetSettingsPathResult" in code
        assert "@dataclass(frozen=True)" in code

    def test_path_operations(self, get_settings_path_graph):
        code = _generate(get_settings_path_graph, self.VI_NAME)
        assert "Path" in code
        assert "mkdir" in code


# ── DAQmx In.vi / Out.vi (DROPPED — see below) ────────────────
#
# DROPPED: TestDAQmxIn and TestDAQmxOut used to build_module() the
# unlicensed .lvkit/cache/samples/DAQmx-Digital-IO/{In,Out}.vi end-to-end and assert
# DAQmx->nidaqmx driver-specific codegen ("nidaqmx.Task", ".start()"/
# ".stop()"/".close()"/".read()" call ordering, parallel-branch
# ThreadPoolExecutor/concurrent.futures from Write+Wait branches, while-loop
# codegen for the Digital-Input Out.vi).
#
# No permissive replacement caller was found: illuminated-g/
# lv-flex-channel-examples' "DAQmx AO/DAQ AO.vi" (MIT) is the only real
# permissive DAQmx caller located (see docs/test-corpus-sources.md), but it
# cannot build_module() end-to-end — it calls a project-local "Read Event.vi"
# unreachable via any shippable search path, and its Analog-Output poly
# variants ("AO Voltage", "Analog 1D Wfm ...") have no vilib_resolver.json
# mapping yet (a separate effort — see "Adding New VILib VIs" in
# CLAUDE.md). ismet55555/LabVIEW-OOP-Classes' Digital-Output caller
# ("DAQ/Digital Output/DO_class/utils/DO_Write.vi", MIT) can't be parsed at
# all: pylabview raises "AttributeError: 'TDObjectCluster' object has no
# attribute 'getNumRepeats'" on its VITS block (a pylabview bug).
#
# The generic constructs these tests incidentally covered (parallel
# branches -> ThreadPoolExecutor, while-loop codegen) still have dedicated
# non-DAQmx coverage: see test_parallel_codegen.py's synthetic
# TestPassthroughBindingsInParallelTier / earlier classes in that file, and
# TestGetSettingsPath above for a real-VI E2E build_module() smoke test.


SET_FP_CONTROL_VI = SAMPLES_ROOT.joinpath(
    "JKI-VI-Tester/source/Utilities/"
    "Set Front Panel Object Control Value.vi"
)


def _generate_cli(vi_path: Path, out_dir: Path, hashseed: str) -> None:
    env = {**os.environ, "PYTHONHASHSEED": hashseed}
    proc = subprocess.run(
        [
            sys.executable,
            str(_GENERATE_SCRIPT),
            str(vi_path),
            "-o",
            str(out_dir),
            "--userlib",
            str(OPENG_USERLIB),
        ],
        env=env,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode in (0, 3), proc.stderr  # 3: partial, a gap warned


def _tree_bytes(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*.py"))
    }


def test_codegen_is_hashseed_deterministic(tmp_path):
    """Generated code must be byte-identical across PYTHONHASHSEED values
    (task #69). The parallel-tier builder traces data dependencies through the
    graph via get_source -> incoming_edges; those edges were yielded in
    hash-randomized construction order, so the discovered tiers (and thus the
    emitted _branch_N structure) varied per run. incoming_edges/outgoing_edges
    now sort by a stable key. This VI exhibited the divergence."""
    _skip_if_missing(SET_FP_CONTROL_VI)
    # Several seeds — a single pair can coincidentally agree even when the bug
    # is present (the divergence depends on which edge lands first), so compare
    # multiple runs against a baseline.
    seeds = ["0", "1", "7", "12345", "99999"]
    trees = []
    for i, seed in enumerate(seeds):
        out = tmp_path / f"seed_{i}"
        _generate_cli(SET_FP_CONTROL_VI, out, seed)
        trees.append(_tree_bytes(out))
    base = trees[0]
    for seed, tree in zip(seeds[1:], trees[1:]):
        assert tree.keys() == base.keys(), f"seed {seed}: different files than baseline"
        diffs = [name for name in base if base[name] != tree[name]]
        assert not diffs, f"seed {seed}: non-deterministic output: {diffs}"


# ── TestCase.lvclass ─────────────────────────────────────────


class TestTestCaseLvclass:
    """E2E: TestCase.lvclass -- the class module has every method as valid
    Python."""

    def _class_module(self, graph: InMemoryVIGraph) -> str:
        keys = graph.list_class_keys()
        (class_key,) = [k for k in keys if Path(k).name == "TestCase.lvclass"]
        out = Path("/pkg")
        paths = {k: out / f"{Path(k).stem.lower()}.py" for k in keys}
        resolver = create_import_resolver(
            "pkg",
            out,
            paths,
            paths[class_key],
            caller_key=class_key,
            graph=graph,
        )
        return build_type_module(graph, class_key, resolver)

    def test_all_methods_generate_valid_python(self, testcase_graph):
        """Every TestCase method must produce syntactically valid Python."""
        code = self._class_module(testcase_graph)
        tree = ast.parse(code)
        (testcase,) = [
            n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "TestCase"
        ]
        methods = [n for n in testcase.body if isinstance(n, ast.FunctionDef)]
        assert len(methods) >= 20, f"Expected 20+ methods, got {len(methods)}"

    def test_no_garbage_in_any_method(self, testcase_graph):
        """No method should contain unresolved placeholders."""
        assert_no_garbage(self._class_module(testcase_graph), "TestCase.lvclass")


# ── IPES (In Place Element Structure) ──────────────────────


@pytest.fixture(scope="module")
def delete_line_graph() -> InMemoryVIGraph:
    _skip_if_missing(DELETE_LINE_VI)
    g = InMemoryVIGraph()
    g.set_library_roots(userlib_root=OPENG_USERLIB)
    g.load_vi(
        str(DELETE_LINE_VI),
        mode=LoadMode.FULL,
    )
    return g


def _find_ipes_nodes(graph, vi_name, nodes) -> list[InPlaceNode]:
    """Recursively find all InPlaceNode instances under ``nodes``."""
    found: list[InPlaceNode] = []
    for node in nodes:
        if isinstance(node, InPlaceNode):
            found.append(node)
        found.extend(
            _find_ipes_nodes(graph, vi_name, graph.child_nodes(node.id, vi_name))
        )
    return found


def _ipes_decompose_recompose(graph, vi_name, ipes_node):
    """The decompose/recompose BORDER children of an IPES -- a ``poser_uid``-
    carrying child with list terminals in ONE direction only (list-out only =
    decompose, list-in only = recompose). Mirrors the removed
    ``operations._classify_ipes_ops``."""
    decompose = []
    recompose = []
    for child in graph.child_nodes(ipes_node.id, vi_name):
        if graph._graph.nodes.get(child.id, {}).get("poser_uid") is None:  # noqa: SLF001
            continue
        has_list_out = any(
            t.nmux_role == "list" and t.direction == "output" for t in child.terminals
        )
        has_list_in = any(
            t.nmux_role == "list" and t.direction == "input" for t in child.terminals
        )
        if has_list_out and not has_list_in:
            decompose.append(child)
        elif has_list_in and not has_list_out:
            recompose.append(child)
    return decompose, recompose


class TestIPESDeleteLine:
    """E2E: Delete Line.vi — IPES inside a case frame."""

    VI_NAME = "Delete Line.vi"

    def test_graph_has_ipes_operation(self, delete_line_graph):
        """Parser → graph → InPlaceNode with boundary children."""
        top = delete_line_graph.top_level_nodes(
            vi_key(delete_line_graph, self.VI_NAME)
        )
        ipes_nodes = _find_ipes_nodes(
            delete_line_graph, vi_key(delete_line_graph, self.VI_NAME), top
        )
        assert len(ipes_nodes) >= 1, "Expected at least one IPES"

    def test_ipes_has_decompose_and_recompose(self, delete_line_graph):
        """IPES must have decompose and recompose boundary children."""
        top = delete_line_graph.top_level_nodes(
            vi_key(delete_line_graph, self.VI_NAME)
        )
        ipes = _find_ipes_nodes(
            delete_line_graph, vi_key(delete_line_graph, self.VI_NAME), top
        )[0]
        decompose, recompose = _ipes_decompose_recompose(
            delete_line_graph, vi_key(delete_line_graph, self.VI_NAME), ipes
        )
        assert len(decompose) >= 1
        assert len(recompose) >= 1

    def test_decompose_has_agg_and_list_terminals(self, delete_line_graph):
        """Decompose op must have agg input + list outputs."""
        top = delete_line_graph.top_level_nodes(
            vi_key(delete_line_graph, self.VI_NAME)
        )
        ipes = _find_ipes_nodes(
            delete_line_graph, vi_key(delete_line_graph, self.VI_NAME), top
        )[0]
        decompose, _recompose = _ipes_decompose_recompose(
            delete_line_graph, vi_key(delete_line_graph, self.VI_NAME), ipes
        )
        dec = decompose[0]
        agg = [t for t in dec.terminals if t.nmux_role == "agg"]
        fields = [t for t in dec.terminals if t.nmux_role == "list"]
        assert len(agg) >= 1, "Decompose needs an agg terminal"
        assert len(fields) >= 1, "Decompose needs list terminals"

    def test_codegen_produces_field_writeback(self, delete_line_graph):
        """Generated code must write back to the same data variable."""
        code = _generate(delete_line_graph, self.VI_NAME)
        assert_valid_python(code, self.VI_NAME)
        # IPES writes modified field back to the input variable
        assert ".__lines" in code, "Expected field write-back"

    def test_same_variable_in_and_out(self, delete_line_graph):
        """Return value must reference the same variable as input."""
        code = _generate(delete_line_graph, self.VI_NAME)
        assert "daqmx_module_configuration_out=daqmx_module_configuration_in" in code


# ── nMux on an LVOOP class's own private data (task #56) ────────────
#
# A Bundle/Unbundle By Name (nMux) whose "agg" terminal is the class's own
# private-data cluster (wired through the "this" refnum) must resolve field
# names from the class's dep_graph, exactly like an anonymous-cluster nMux
# resolves them from inline type_map fields. Regression coverage for the
# "Type resolution needed for 'field[N]'" failure (task #56): GetTestsRun.vi
# is a single-field Unbundle By Name on TestResult.lvclass's private data —
# the same node shape as the originally-reported failure (Method1.vi, an
# LV-8.2-era VI whose TM80 resource pylabview cannot parse at all — a
# pylabview extraction gap, not a codegen bug; see
# scratchpad/task56_findings.md). TestResult_Init.vi covers the BUNDLE
# direction (multi-field Bundle By Name, LVOOP constructor pattern).


class TestClassPrivateDataNmux:
    """E2E: nMux unbundle/bundle of an LVOOP class's own private data."""

    @pytest.mark.needs_samples
    def test_unbundle_generates_and_executes(self):
        """GetTestsRun.vi: single-field Unbundle By Name on private data.

        Must resolve the ``testsRun`` field name (not raise
        TypeResolutionNeeded) and, when executed, read the real value off
        the "this" object.
        """
        _skip_if_missing(GET_TESTS_RUN_VI)
        graph = InMemoryVIGraph()
        graph.load_vi(str(GET_TESTS_RUN_VI))

        vi_name = vi_key(graph, "TestResult.lvclass:GetTestsRun.vi")
        ctx = graph.get_vi_context(vi_name)
        code = build_module(ctx, vi_name, graph=graph)
        assert_valid_python(code, vi_name)
        assert ".__testsrun" in code, "Expected attribute access on the class field"

        ns = exec_module(code, "<GetTestsRun.vi>").__dict__
        # Generated alone, outside its class body, the field keeps the name it
        # is written with (the class module stores it as `_TestResult__testsrun`).
        this = types.SimpleNamespace(**{"__testsrun": 42})
        result = ns["gettestsrun"](this)
        assert result.testsrun == 42
        assert result.testresult_out is this

    @pytest.mark.needs_samples
    def test_bundle_generates_and_executes(self):
        """TestResult_Init.vi: multi-field Bundle By Name (constructor)
        writing several fields onto the class's own private data.

        Must resolve every field name and, when executed, write the real
        values onto the "this" object.
        """
        _skip_if_missing(TESTRESULT_INIT_VI)
        graph = InMemoryVIGraph()
        graph.load_vi(str(TESTRESULT_INIT_VI))

        vi_name = vi_key(graph, "TestResult.lvclass:TestResult_Init.vi")
        ctx = graph.get_vi_context(vi_name)
        code = build_module(ctx, vi_name, graph=graph)
        assert_valid_python(code, vi_name)

        ns = exec_module(code, "<TestResult_Init.vi>").__dict__
        this = types.SimpleNamespace()
        result = ns["testresult_init"](
            testresult_in=this, resultstatuschangedeventref="event_ref"
        )
        out = result.testresult_out
        assert out is this
        fields = vars(out)
        assert fields["__testsrun"] == 0
        assert fields["__shouldstop"] is False
        # errors/failures are arrays: an empty array constant is a real empty
        # list, not the string "[]" (that was the array-constant-as-string bug).
        assert fields["__errors"] == []
        assert fields["__failures"] == []
        assert fields["__resultstatuschangedeventref"] == "event_ref"


# ── Uninitialized shift register + First Call? (functional-global idiom) ──


class TestU16ChangedPersistentState:
    """E2E: U16 Changed__ogtk.vi -- the OpenG LV2/functional-global idiom.

    An uninitialized shift register (previous value, persists ACROSS
    CALLS) combined with a First Call? primitive (stateful per call
    site). Both lower to module-level globals (codegen/nodes/loop.py's
    uninitialized-SR branch, codegen/nodes/first_call.py) -- this test
    proves the generated module actually behaves statefully across
    repeated calls, not just that it parses.
    """

    @pytest.mark.needs_samples
    def test_generates_module_globals_not_a_constant(self):
        _skip_if_missing(U16_CHANGED_VI)
        graph = InMemoryVIGraph()
        graph.load_vi(str(U16_CHANGED_VI))

        vi_name = vi_key(graph, "U16 Changed__ogtk.vi")
        ctx = graph.get_vi_context(vi_name)
        code = build_module(ctx, vi_name, graph=graph)
        assert_valid_python(code, vi_name)

        assert "_lv_state_" in code
        assert "_lv_first_call_" in code
        # Both persist via `global` in the function body -- not just
        # seeded once at module import and never touched again.
        assert code.count("global") >= 2

    @pytest.mark.needs_samples
    def test_first_call_true_only_once_then_persists_previous_value(self):
        """Call the generated function three times with the SAME u16
        value (10, 10, 10). The First Call? term dominates on call 1
        (changed=True unconditionally per the graph's wiring -- see
        loop.py/first_call.py docstrings and the task report's note on
        the 1105/"Not first_call" polarity); on later calls the
        previous-value module global must reflect the last call's input,
        not the type default."""
        _skip_if_missing(U16_CHANGED_VI)
        graph = InMemoryVIGraph()
        graph.load_vi(str(U16_CHANGED_VI))

        vi_name = vi_key(graph, "U16 Changed__ogtk.vi")
        ctx = graph.get_vi_context(vi_name)
        code = build_module(ctx, vi_name, graph=graph)

        ns = exec_module(code, "<U16 Changed__ogtk.vi>").__dict__
        func = ns["u16_changed__ogtk"]

        state_globals = [k for k in ns if k.startswith("_lv_state_")]
        first_call_globals = [k for k in ns if k.startswith("_lv_first_call_")]
        assert len(state_globals) == 1
        assert len(first_call_globals) == 1
        state_name = state_globals[0]
        first_call_name = first_call_globals[0]

        # Fresh module: SR seeded to the U16 type default (0), First
        # Call? flag seeded True.
        assert ns[state_name] == 0
        assert ns[first_call_name] is True

        func(10)
        # First Call? flips permanently False after the very first call.
        assert ns[first_call_name] is False
        # The shift register now holds the value written this call (10),
        # NOT the stale pre-call default -- this is the exact bug this
        # task fixes (previously the SR was silently dropped entirely).
        assert ns[state_name] == 10

        func(7)
        assert ns[first_call_name] is False
        assert ns[state_name] == 7

        func(20)
        assert ns[state_name] == 20

    @pytest.mark.needs_samples
    def test_state_persists_independently_per_generated_module(self):
        """Two SEPARATE exec'd copies of the generated module (simulating
        two independent processes/imports) must not share state -- each
        module namespace owns its own globals."""
        _skip_if_missing(U16_CHANGED_VI)
        graph = InMemoryVIGraph()
        graph.load_vi(str(U16_CHANGED_VI))

        vi_name = vi_key(graph, "U16 Changed__ogtk.vi")
        ctx = graph.get_vi_context(vi_name)
        code = build_module(ctx, vi_name, graph=graph)

        ns_a: dict = {}
        ns_b: dict = {}
        exec_generated(code, ns_a, "<a>")  # noqa: S102
        exec_generated(code, ns_b, "<b>")  # noqa: S102

        ns_a["u16_changed__ogtk"](99)

        state_name_a = next(k for k in ns_a if k.startswith("_lv_state_"))
        state_name_b = next(k for k in ns_b if k.startswith("_lv_state_"))
        assert ns_a[state_name_a] == 99
        assert ns_b[state_name_b] == 0  # untouched -- separate namespace


class TestShiftRegisterAccumulation:
    """Accumulate-in-loop shift registers whose next-iteration value is wired
    through a case-structure output tunnel. Guards the exact bug this task
    fixes: the initialized SR must feed back each iteration AND the case output
    tunnel must merge each frame's value -- otherwise the loop silently returns
    empty. Executes the generated logic and asserts real output."""

    VI_NAME = "Search 1D Array (I32)__ogtk.vi"

    def _func(self):
        _skip_if_missing(SEARCH_1D_I32_VI)
        graph = InMemoryVIGraph()
        graph.set_library_roots(userlib_root=OPENG_USERLIB)
        graph.load_vi(str(SEARCH_1D_I32_VI))
        code = _generate(graph, self.VI_NAME)
        assert_valid_python(code, self.VI_NAME)
        assert_no_garbage(code, self.VI_NAME)
        ns = exec_module(code, "<search_1d_array_i32>").__dict__
        return ns["search_1d_array_i32__ogtk"]

    @pytest.mark.needs_samples
    def test_accumulates_every_matching_index(self):
        """Search must return ALL matching indices, not [] -- the accumulator
        SR (via a case output tunnel) and the search-cursor SR both advance."""
        func = self._func()
        assert list(func([5, 3, 5, 7, 5], 5).indices_of_elements) == [0, 2, 4]
        assert list(func([1, 2, 3], 2).indices_of_elements) == [1]

    @pytest.mark.needs_samples
    def test_no_match_returns_empty(self):
        func = self._func()
        assert list(func([1, 2, 3], 9).indices_of_elements) == []

    @pytest.mark.needs_samples
    def test_build_is_idempotent(self):
        """A second build over the SAME graph produces byte-identical output:
        var_name scratch is cleared per build, so a re-generation never resolves
        through the prior run's stale bindings (the flakiness this guards)."""
        _skip_if_missing(SEARCH_1D_I32_VI)
        graph = InMemoryVIGraph()
        graph.set_library_roots(userlib_root=OPENG_USERLIB)
        graph.load_vi(str(SEARCH_1D_I32_VI))
        c1 = _generate(graph, self.VI_NAME)
        c2 = _generate(graph, self.VI_NAME)
        assert c1 == c2


class TestClusterBundleUnbundle:
    """Positional Bundle/Unbundle over an anonymous cluster (Sort 1D Array
    bundles value+index, sorts the cluster array, unbundles). Guards two bugs:
    the classic (positional) Bundle assigned every field to index 0 (so both
    fields unbundled as ``.numeric``), and a Bundle with no incoming cluster
    wire emitted nothing (empty loop body). Executes the generated sort."""

    VI_NAME = "Sort 1D Array (I32)__ogtk.vi"

    def _func(self):
        _skip_if_missing(SORT_1D_I32_VI)
        graph = InMemoryVIGraph()
        graph.set_library_roots(userlib_root=OPENG_USERLIB)
        graph.load_vi(str(SORT_1D_I32_VI))
        code = _generate(graph, self.VI_NAME)
        assert_valid_python(code, self.VI_NAME)
        assert_no_garbage(code, self.VI_NAME)
        # The anonymous (value, index) cluster is a tuple, not attribute access.
        assert ".numeric" not in code
        ns = exec_module(code, "<sort_1d_array_i32>").__dict__
        return ns["sort_1d_array_i32__ogtk"]

    @pytest.mark.needs_samples
    def test_ascending_sorts_and_tracks_pointers(self):
        func = self._func()
        r = func([3, 1, 2], order=0)  # order 0 = ascending
        assert list(r.sorted_array_out) == [1, 2, 3]
        assert list(r.sorted_pointers) == [1, 2, 0]  # original indices

    @pytest.mark.needs_samples
    def test_descending(self):
        func = self._func()
        r = func([3, 1, 2], order=1)  # order 1 = descending
        assert list(r.sorted_array_out) == [3, 2, 1]


class TestTrimWhitespace:
    """Trim Whitespace (String): two conditional scan loops (last-value output
    tunnels) index a 33-entry whitespace table by a raw byte (Index Array
    out-of-range -> default). Exercises three fixes together: For-loop last-value
    tunnels, unique names for multiple last-value tunnels on one loop, and Index
    Array's out-of-range-to-default semantics. Executes the generated code."""

    VI_NAME = "Trim Whitespace (String)__ogtk.vi"

    def _func(self):
        _skip_if_missing(TRIM_WHITESPACE_VI)
        graph = InMemoryVIGraph()
        graph.set_library_roots(userlib_root=OPENG_USERLIB)
        graph.load_vi(str(TRIM_WHITESPACE_VI))
        code = _generate(graph, self.VI_NAME)
        assert_valid_python(code, self.VI_NAME)
        ns = exec_module(code, "<trim>").__dict__
        return ns["trim_whitespace_string__ogtk"]

    @pytest.mark.needs_samples
    def test_trims_leading_and_trailing_whitespace(self):
        func = self._func()
        mode = "remove_leading_and_trailing"
        # The enum "Remove (leading and trailing)" is 0=leading, 1=trailing,
        # 2=both (from the VI's own enum labels + the case selector tables) —
        # mode 2 is "both", NOT mode 0.
        assert func("  hi there  ", **{mode: 2}).string_out == "hi there"
        assert func("\t\tabc\t", **{mode: 2}).string_out == "abc"
        # no whitespace: unchanged
        assert func("nows", **{mode: 2}).string_out == "nows"
        assert func("   ", **{mode: 2}).string_out == ""  # all whitespace
        assert func("  lead", **{mode: 2}).string_out == "lead"
        assert func("trail  ", **{mode: 2}).string_out == "trail"

    @pytest.mark.needs_samples
    def test_trims_one_side_per_mode(self):
        func = self._func()
        mode = "remove_leading_and_trailing"
        # 0 = leading only, 1 = trailing only (per the enum labels).
        assert func("  hi  ", **{mode: 0}).string_out == "hi  "
        assert func("  hi  ", **{mode: 1}).string_out == "  hi"
