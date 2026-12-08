"""Tests for type dependency loading (graph/loading.py).

Covers _load_dependency and load_typedef — the paths that resolve class/typedef
references in a VI's type_map.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.loading import LoadMode
from tests.samples import SAMPLES_ROOT

SAMPLES = SAMPLES_ROOT
TESTCASE_DIR = SAMPLES / "JKI-VI-Tester" / "source" / "Classes" / "TestCase"
TESTRESULT_DIR = SAMPLES / "JKI-VI-Tester" / "source" / "Classes" / "TestResult"
ADDERROR_VI = TESTRESULT_DIR / "addError.vi"
RUN_VI = TESTCASE_DIR / "run.vi"
TESTCASE_LVCLASS = TESTCASE_DIR / "TestCase.lvclass"


@pytest.mark.skipif(
    not ADDERROR_VI.exists(),
    reason="JKI-VI-Tester samples not available",
)
class TestLoadVIWithTypeDependencies:
    """Loading a VI should pull class/typedef deps into dep_graph."""

    @pytest.mark.needs_samples
    def test_class_dependency_loaded(self):
        """addError.vi references TestResult.lvclass — it should appear in dep_graph."""
        graph = InMemoryVIGraph()
        graph.load_vi(ADDERROR_VI, mode=LoadMode.FULL)

        # TestResult.lvclass should be in dep_graph as a class node
        # (not just as part of the VI name "TestResult.lvclass:addError.vi")
        class_nodes = [
            n for n in graph._dep_graph.nodes if n.endswith("TestResult.lvclass")
        ]
        assert len(class_nodes) >= 1, (
            "TestResult.lvclass not in dep_graph. "
            f"Nodes: {list(graph._dep_graph.nodes)}"
        )

    @pytest.mark.needs_samples
    def test_typedef_dependency_loaded(self):
        """addError.vi references .ctl typedefs — they should be in dep_graph."""
        graph = InMemoryVIGraph()
        graph.load_vi(ADDERROR_VI, mode=LoadMode.FULL)

        all_nodes = list(graph._dep_graph.nodes)
        ctl_refs = [n for n in all_nodes if ".ctl" in n]
        # Typedefs should be tracked (loaded or stubbed)
        assert len(ctl_refs) >= 1, (
            f"No .ctl references in dep_graph. Nodes: {all_nodes}"
        )


class TestEnsureTypeLoaded:
    """_load_dependency: load or stub a class dependency."""

    def test_stub_for_missing_class(self):
        graph = InMemoryVIGraph()
        graph._load_dependency(
            "NonExistent.lvclass",
            None,
            Path("/nonexistent/caller.vi"),
        )
        assert graph._dep_graph.has_node("NonExistent.lvclass")
        assert "NonExistent.lvclass" in graph._stubs

    def test_already_loaded_is_skipped(self):
        graph = InMemoryVIGraph()
        graph._dep_graph.add_node("Already.lvclass", node_type="class")
        initial_count = graph._dep_graph.number_of_nodes()

        graph._load_dependency(
            "Already.lvclass",
            None,
            Path("/nonexistent/caller.vi"),
        )
        assert graph._dep_graph.number_of_nodes() == initial_count

    def test_qualified_name_extracts_leaf(self):
        """Qualified name extracts leaf for file search."""
        graph = InMemoryVIGraph()
        graph._load_dependency(
            "SomeLib.lvlib:Missing.lvclass",
            None,
            Path("/nonexistent/caller.vi"),
        )
        # Should be stubbed under the full qualified name
        assert graph._dep_graph.has_node("SomeLib.lvlib:Missing.lvclass")
        assert "SomeLib.lvlib:Missing.lvclass" in graph._stubs


class TestEnsureTypedefLoaded:
    """_load_dependency: load or stub a typedef dependency."""

    def test_stub_for_missing_typedef(self):
        graph = InMemoryVIGraph()
        graph._load_dependency(
            "Missing.ctl",
            None,
            Path("/nonexistent/caller.vi"),
        )
        assert graph._dep_graph.has_node("Missing.ctl")
        assert "Missing.ctl" in graph._stubs

    def test_already_loaded_is_skipped(self):
        graph = InMemoryVIGraph()
        graph._dep_graph.add_node("Known.ctl", node_type="typedef")
        initial_count = graph._dep_graph.number_of_nodes()

        graph._load_dependency(
            "Known.ctl",
            None,
            Path("/nonexistent/caller.vi"),
        )
        assert graph._dep_graph.number_of_nodes() == initial_count


DCAF_VI = (
    SAMPLES
    / "DCAF-DAQModule"
    / "source"
    / "testing"
    / "Create Test Configuration.vi"
)


@pytest.mark.skipif(
    not DCAF_VI.exists(),
    reason="DCAF-DAQModule samples not available",
)
class TestTypedefRefDoesNotDuplicateStub:
    """A typedef the VI links by a qualified VICC ref (recorded caller-relative
    path) AND also carries as a BARE ``typedef_name`` in its type_map must
    resolve to ONE path-keyed node — never a second bare-name stub node beside
    the resolved one. Regression: PATH is the dep-graph identity, so a
    path-less bare ref must route onto the already-resolved node, not spawn a
    duplicate (``_load_dependency``'s pre-stub caller-scoped guard)."""

    @pytest.mark.needs_samples
    def test_resolvable_typedef_has_no_bare_name_duplicate(self):
        graph = InMemoryVIGraph()
        graph.load_vi(DCAF_VI, mode=LoadMode.MINIMAL)
        dg = graph._dep_graph
        for leaf in ("Parameters.ctl", "Line.ctl", "Measurement Type.ctl"):
            resolved = [
                n
                for n in dg.nodes
                if n.endswith(leaf)
                and Path(n).name != n  # a path node, not a bare name
                and n not in graph._stubs
            ]
            assert len(resolved) >= 1, f"{leaf}: no resolved path node"
            # The BARE name must NOT exist as its own (stub) node beside it.
            assert not dg.has_node(leaf), (
                f"{leaf}: bare-name duplicate stub node exists beside the "
                f"resolved path node(s) {resolved}"
            )
