"""Tests for lvkit diff — comparing two VI versions."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from lvkit.graph.core import InMemoryVIGraph, _node_order_key
from lvkit.graph.diff import (
    diff_to_dict,
    diff_uid,
    format_diff,
    netlist_diff_rows,
)
from lvkit.graph.diff_frames import FramePairs, FrameStep
from lvkit.graph.loading import LoadMode
from lvkit.graph.models import (
    CaseStructureNode,
    ConstantNode,
    ExecutionProps,
    KindProps,
    LockState,
    PrimitiveNode,
    Reentrancy,
    SequenceNode,
    TypedefStatus,
    VINode,
    VIProperties,
)
from lvkit.models import (
    CaseFrame,
    LVType,
    LVTypeKind,
    SelectorRange,
    SequenceFrame,
    SequenceKind,
    TunnelTerminal,
)
from lvkit.parser.layout import Layout
from lvkit.render_view import RenderView
from tests.helpers import vi_key
from tests.samples import SAMPLES_ROOT

# Two structurally different, real permissively-licensed VIs (no relation to
# each other) stand in for the old In.vi/Out.vi pair — genuinely different
# signature, operations, and structures, verified by hand:
#   VI_A: DAQmx AO/DAQ AO.vi (MIT, illuminated-g/lv-flex-channel-examples) —
#       has "DAQmx Write.vi" and a "While Loop" structure.
#   VI_B: JKI-EasyXML's "test TCX read (installed 71).vi" (BSD-3-Clause) —
#       has a "Flat Sequence" structure and adds "Tree"/"tag index"/
#       "child name"/"text" front-panel controls VI_A doesn't have (its
#       connector pane is unwired).
# Every test here diffs real VIs from the local-only corpus.
pytestmark = pytest.mark.needs_samples

VI_A = SAMPLES_ROOT.joinpath("lv-flex-channel-examples/DAQmx AO/DAQ AO.vi")
VI_B = SAMPLES_ROOT.joinpath(
    "JKI-EasyXML/Source/Fast Parser/"
    "test TCX read (installed 71).vi"
)


def _load(vi_path: Path, *, layout: bool = False) -> tuple[InMemoryVIGraph, str]:
    if not vi_path.exists():
        pytest.skip(f"{vi_path} not present on this machine")
    graph = InMemoryVIGraph()
    graph.load_vi(str(vi_path), mode=LoadMode.NONE, layout=layout)
    vi_name = vi_key(graph, vi_path.name)
    return graph, vi_name


def _depth(line: str) -> int:
    """Nesting depth of one netlist-diff line: gutter is column 0
    (``f"{g} {'  '*depth}{content}"``), so depth is the leading-space count
    AFTER the "<gutter><space>" prefix, halved (2 spaces/level)."""
    rest = line[2:]
    return (len(rest) - len(rest.lstrip(" "))) // 2


# ── Diff TEXT report: ONE recursive netlist-form tree, concise default +
# --verbose (both project the SAME UID-keyed ChangeMap AND the SAME
# containment tree -- see diff.py's ``format_diff``/``_netlist_diff``)
# ──────────────────────────────────────────────────────────────────────


class TestFormatDiffConcise:
    """The default (non-verbose) tier: the recursive composition tree,
    changes only -- no Signature section, no unchanged-node tally."""

    def test_identical_vi_produces_empty_report(self):
        ga, na = _load(VI_A)
        gb, nb = _load(VI_A)
        assert format_diff(ga, gb, na, nb) == ""

    def test_different_vis_detect_operation_changes(self):
        ga, na = _load(VI_A)
        gb, nb = _load(VI_B)
        result = format_diff(ga, gb, na, nb)
        assert result != ""
        # VI_A has DAQmx Write.vi, VI_B doesn't.
        assert "DAQmx Write.vi" in result

    def test_different_vis_detect_structure_changes(self):
        ga, na = _load(VI_A)
        gb, nb = _load(VI_B)
        result = format_diff(ga, gb, na, nb)
        # VI_A has a While Loop, VI_B has a Flat Sequence -- structures render
        # as netlist scope headers (locked syntax), not the diagram's own name.
        assert "sequence:" in result or "while (" in result

    def test_concise_omits_connector_pane_section(self):
        # Connector-pane changes ARE ordinary kind="connector_pane" leaves in
        # the UID-keyed ChangeMap now (see format_diff's docstring), but stay
        # a --verbose-only depth add for TEXT: format_diff filters kind==
        # "connector_pane" rows out of the concise tier. VI_A has an 'Action'
        # connector-pane input; VI_B's connector pane is unwired, so this VI
        # pair always has connector-pane changes to omit.
        ga, na = _load(VI_A)
        gb, nb = _load(VI_B)
        concise = format_diff(ga, gb, na, nb)
        verbose = format_diff(ga, gb, na, nb, verbose=True)
        assert "▭ input Action" not in concise
        assert "▭ input Action" in verbose

    def test_concise_omits_unchanged_node_tally(self, vi_diff_pair):
        ga, na = _load(vi_diff_pair.base)
        gb, nb = _load(vi_diff_pair.head)
        result = format_diff(ga, gb, na, nb)
        assert "unchanged" not in result

    def test_concise_is_already_the_full_tree(self, vi_diff_pair):
        # The depth axis (--verbose) no longer gates NESTING -- both tiers
        # project the SAME netlist-diff tree (see format_diff's docstring).
        # run_base/run_head wraps several existing nodes in a NEW case (uid
        # 3870, node_type "select" -- a structure must never be named after
        # a node nested in its own frame, see SelectHandler) containing the
        # real subVI call "addSkipped.vi" (node 4117). The new case's
        # selector is itself fed THROUGH its own input tunnel from a
        # sibling "Bundle/Unbundle By Name" node -- _resolve_source hops
        # through the tunnel to that real producer instead of naming the
        # case after whatever it finds sitting at the tunnel terminal.
        # scope_header line, a nested frame sub-header for "True", and the
        # new node's instance line beneath it, all in the DEFAULT report.
        ga, na = _load(vi_diff_pair.base)
        gb, nb = _load(vi_diff_pair.head)
        result = format_diff(ga, gb, na, nb)
        assert "+ " in result
        assert "case (Unbundle By Name#2" in result
        assert '"True":' in result
        assert "addSkipped.vi" in result.split('"True":', 1)[1]
        # nested one level deeper than the structure's own header line
        lines = result.splitlines()
        struct_i = next(
            i
            for i, ln in enumerate(lines)
            if ln.startswith("+ ") and "case (Unbundle By Name#2" in ln
        )
        frame_i = next(
            i for i, ln in enumerate(lines[struct_i:], struct_i) if '"True":' in ln
        )
        node_i = next(
            i
            for i, ln in enumerate(lines[frame_i:], frame_i)
            if "addSkipped.vi" in ln and i != struct_i
        )
        assert _depth(lines[struct_i]) < _depth(lines[frame_i]) < _depth(lines[node_i])

    def test_unchanged_container_gets_no_header_but_still_nests(self, vi_diff_pair):
        # The OTHER added node (1065) sits in an UNCHANGED case (753) --
        # unlike case 3870 above, 753's own scope_header line has a SPACE
        # gutter (it didn't change itself), but its frame still docks 1065
        # under a quoted frame sub-header rather than showing it flat.
        ga, na = _load(vi_diff_pair.base)
        gb, nb = _load(vi_diff_pair.head)
        cmap = diff_uid(ga, gb, na, nb)
        by_uid = {c.uid: c for c in cmap.changes if c.kind == "node"}
        assert by_uid["1065"].container_uid == "753"
        result = format_diff(ga, gb, na, nb)
        assert "+ " in result
        assert "Unbundle By Name#2" in result
        lines = result.splitlines()
        node_i = next(
            i
            for i, ln in enumerate(lines)
            if ln.startswith("+ ") and "Unbundle By Name#2" in ln
        )
        assert node_i > 0
        # its line is indented under SOME quoted frame header above it
        assert any('":' in lines[j] for j in range(node_i))
        # 753's own case header is SPACE-gutter context, not a +/-/~ change
        struct_i = next(
            i for i, ln in enumerate(lines) if "case (Unbundle By Name#1" in ln
        )
        assert lines[struct_i].startswith("  ")  # space gutter, not +/-/~

    def test_gutter_tag_applies_to_both_struct_and_node_lines(self, vi_diff_pair):
        # The "+"/"-"/"~" gutter is orthogonal to WHAT changed (a structure's
        # scope_header vs. a node's instance_line) -- the same tag prefixes
        # both kinds of content.
        ga, na = _load(vi_diff_pair.base)
        gb, nb = _load(vi_diff_pair.head)
        result = format_diff(ga, gb, na, nb)
        assert "+ " in result
        assert "case (Unbundle By Name#2" in result
        assert "addSkipped.vi#2" in result
        lines = result.splitlines()
        struct_line = next(
            ln
            for ln in lines
            if ln.startswith("+ ") and "case (Unbundle By Name#2" in ln
        )
        node_line = next(ln for ln in lines if "addSkipped.vi#2" in ln)
        assert struct_line.startswith("+ ")
        assert node_line.startswith("+ ")

    def test_removed_wire_not_suppressed_by_sibling_added_node_change(
        self, vi_diff_pair
    ):
        # The removed wire's sink shares a containment path with an added
        # "Bundle/Unbundle By Name" node, but the two are DIFFERENT changes
        # (removed vs. added) -- a deletion must always show, even when an
        # unrelated addition happens to live at the same path. Only a wire
        # sharing its OWN change value (added wire + added node) is
        # redundant with that node's instance_line and gets suppressed. The
        # removed wire's source is an nMux (Bundle/Unbundle By Name) output,
        # so the label is the resolved FIELD name (``isSkipped``, stamped by
        # ``op_walk.stamp_nmux_lane_names`` from the VI's own embedded
        # class private-data snapshot -- this pair loads with
        # ``LoadMode.NONE``, no search path, so the owning class itself
        # never resolves), not the generic node name.
        ga, na = _load(vi_diff_pair.base)
        gb, nb = _load(vi_diff_pair.head)
        result = format_diff(ga, gb, na, nb)
        lines = result.splitlines()
        wire_line = next(ln for ln in lines if "x = isSkipped" in ln)
        assert wire_line.startswith("- ")

    def test_no_section_headers(self, vi_diff_pair):
        # #31: no Operations:/Wiring:/Structures: sections -- every change
        # reads inline in the ONE composition tree.
        ga, na = _load(vi_diff_pair.base)
        gb, nb = _load(vi_diff_pair.head)
        result = format_diff(ga, gb, na, nb)
        assert "Operations:" not in result
        assert "Wiring:" not in result
        assert "Structures:" not in result


class TestFormatDiffVerbose:
    """--verbose: the SAME composition tree, PLUS kind="connector_pane"
    leaves (connector-pane terminal changes -- verbose-only, unlike
    property changes, which show in both tiers), modified-value old->new
    detail, and a trailing unchanged-node tally -- same ChangeMap, more
    depth, never a different shape."""

    def test_identical_vi_produces_empty_report(self):
        ga, na = _load(VI_A)
        gb, nb = _load(VI_A)
        assert format_diff(ga, gb, na, nb, verbose=True) == ""

    def test_different_vis_detect_operation_changes(self):
        ga, na = _load(VI_A)
        gb, nb = _load(VI_B)
        result = format_diff(ga, gb, na, nb, verbose=True)
        assert "DAQmx Write.vi" in result

    def test_different_vis_detect_structure_changes(self):
        ga, na = _load(VI_A)
        gb, nb = _load(VI_B)
        result = format_diff(ga, gb, na, nb, verbose=True)
        assert "sequence:" in result or "while (" in result

    def test_different_vis_detect_connector_pane_changes(self):
        # Connector-pane changes are ordinary kind="connector_pane" leaves,
        # rendered (verbose-only) under a "Connector pane:" group folder at the
        # tree ROOT, leading every node/structure change, with the terminal
        # glyph (▭). VI_A has an 'Action' connector-pane input; VI_B's pane is
        # unwired -> a removal (-).
        ga, na = _load(VI_A)
        gb, nb = _load(VI_B)
        result = format_diff(ga, gb, na, nb, verbose=True)
        assert "Connector pane:" in result
        assert any(
            line.startswith("-") and "▭ input Action" in line
            for line in result.splitlines()
        )

    def test_tree_leaf_numbers_are_sequential_mixed(self):
        # The change-number badges must read 1,2,3... down the tree. On a REAL
        # mixed diff -- two DIFFERENT VIs (node/constant/terminal/structure +
        # connector-pane changes) PLUS a flipped property -- diff_uid's
        # _reorder_by_tree sorts CHANGES into tree-leaf order, so the tree's
        # leaf change-indices come out exactly 0,1,2,... A property-only diff is
        # trivially sequential; this guards the interleaved multi-kind case.
        ga, na = _load(VI_A)
        gb, nb = _load(VI_B)
        gb._vi_properties[nb] = VIProperties(
            lock_state=LockState.PASSWORD_PROTECTED,
            execution=ExecutionProps(reentrancy=Reentrancy.SHARED_CLONE),
            kind=KindProps(typedef_status=TypedefStatus.STRICT_TYPEDEF),
        )
        changes = diff_to_dict(ga, gb, na, nb)["changes"]
        assert {"property", "connector_pane", "node"} <= {c["kind"] for c in changes}
        index_of = {c["uid"]: i for i, c in enumerate(changes)}
        tree_indices = [
            index_of[r.uid]
            for r in netlist_diff_rows(ga, gb, na, nb)
            if r.uid is not None and r.uid in index_of
        ]
        assert tree_indices == list(range(len(tree_indices)))

    def test_format_produces_readable_output(self):
        ga, na = _load(VI_A)
        gb, nb = _load(VI_B)
        result = format_diff(ga, gb, na, nb, verbose=True)
        assert "▭ input Action" in result
        assert "▭ control Tree" in result
        assert "DAQmx Write.vi" in result

    def test_verbose_tree_matches_concise_tree(self, vi_diff_pair):
        # The node/structure/wire tree is IDENTICAL between tiers. Verbose adds
        # Signature (before) and the unchanged-node tally (after), and gives each
        # CONSTANT row its value -- concise omits constant values so a long
        # string can't bloat a row (the value still lives in the JSON and the
        # diagram panes). This pair has exactly one (added, float 0.0) constant.
        ga, na = _load(vi_diff_pair.base)
        gb, nb = _load(vi_diff_pair.head)
        concise = format_diff(ga, gb, na, nb)
        verbose = format_diff(ga, gb, na, nb, verbose=True)
        common = len(diff_uid(ga, gb, na, nb).common_node_uids)
        assert "○ DBL constant" in concise
        expected = (
            concise.replace("○ DBL constant", "○ DBL constant = 0.0")
            + f"\n\n({common} unchanged nodes)"
        )
        assert verbose == expected

    def test_unchanged_node_tally_present(self, vi_diff_pair):
        ga, na = _load(vi_diff_pair.base)
        gb, nb = _load(vi_diff_pair.head)
        cmap = diff_uid(ga, gb, na, nb)
        result = format_diff(ga, gb, na, nb, verbose=True)
        assert f"({len(cmap.common_node_uids)} unchanged nodes)" in result

    def test_no_duplicated_wiring_lines(self, vi_diff_pair):
        # The one genuine REMOVED wire for this pair (see TestWireChanges)
        # still renders exactly once, as its own "- " deletion line -- it is
        # not duplicated by, nor hidden behind, the added sibling node's own
        # instance_line at the same containment path (see
        # test_removed_wire_not_suppressed_by_sibling_added_node_change).
        ga, na = _load(vi_diff_pair.base)
        gb, nb = _load(vi_diff_pair.head)
        result = format_diff(ga, gb, na, nb, verbose=True)
        lines = result.splitlines()
        assert sum(1 for ln in lines if "x = isSkipped" in ln) == 1
        wire_line = next(ln for ln in lines if "x = isSkipped" in ln)
        assert wire_line.startswith("- ")


# ── netlist-form TEXT diff on the JKI VI-Tester run.vi pair ───────────
#
# The ``vi_diff_pair`` fixture (conftest): two revisions of one sample VI.


class TestNetlistFormDiffOnJKIPair:
    """The netlist-form TEXT diff (Phase 2) exercised against a real,
    non-trivial VI pair -- proves the format on genuine data, not just the
    synthetic run_base/run_head fixture above."""

    def test_default_report(self, vi_diff_pair):
        ga, na = _load(vi_diff_pair.base)
        gb, nb = _load(vi_diff_pair.head)
        result = format_diff(ga, gb, na, nb)

        assert "case (" in result
        assert any(ln.startswith("+ ") for ln in result.splitlines())
        assert "addSkipped" in result
        assert "⬚" not in result
        assert "◻" not in result
        assert "↔" not in result
        # The removed wire (base uid 1820) must always show as a deletion,
        # even though it shares a containment path with an added node --
        # a deletion is never suppressed by an unrelated addition. Its
        # source is an nMux (Bundle/Unbundle By Name) output, so the label
        # is the resolved FIELD net (``isSkipped``, via
        # ``Terminal.nmux_field_index``/``op_walk._nmux_raw_field_name``),
        # not the generic node name.
        wire_line = next(ln for ln in result.splitlines() if "x = isSkipped" in ln)
        assert wire_line.startswith("- ")

    def test_verbose_report(self, vi_diff_pair):
        ga, na = _load(vi_diff_pair.base)
        gb, nb = _load(vi_diff_pair.head)
        result = format_diff(ga, gb, na, nb, verbose=True)

        assert "case (" in result
        assert any(ln.startswith("+ ") for ln in result.splitlines())
        assert "addSkipped" in result
        assert "⬚" not in result
        assert "◻" not in result
        assert "↔" not in result
        wire_line = next(ln for ln in result.splitlines() if "x = isSkipped" in ln)
        assert wire_line.startswith("- ")

    def test_deterministic_across_hash_seeds(self, vi_diff_pair):

        script = (
            "import hashlib\n"
            "from pathlib import Path\n"
            "from lvkit.graph.core import InMemoryVIGraph\n"
            "from lvkit.graph.diff import format_diff\n"
            "from lvkit.load_mode import LoadMode\n"
            "def _load(p):\n"
            "    g = InMemoryVIGraph()\n"
            "    key = g.load_vi(str(p), mode=LoadMode.NONE, layout=False)\n"
            "    return g, key\n"
            f"ga, na = _load(Path({str(vi_diff_pair.base)!r}))\n"
            f"gb, nb = _load(Path({str(vi_diff_pair.head)!r}))\n"
            "out = format_diff(ga, gb, na, nb, verbose=True)\n"
            "print(hashlib.sha256(out.encode()).hexdigest())\n"
        )

        digests = []
        for seed in ("0", "1234567"):
            result = subprocess.run(
                [sys.executable, "-c", script],
                cwd=Path(__file__).resolve().parent.parent,
                env={**os.environ, "PYTHONHASHSEED": seed},
                capture_output=True,
                text=True,
                timeout=60,
                encoding="utf-8",
            )
            assert result.returncode == 0, result.stderr
            digests.append(result.stdout.strip())
        assert digests[0] == digests[1]


# ── UID change-map: synthetic-graph fixtures (constants #11 / frames) ──
#
# We can't author .vi files (no LabVIEW), so the constant-modified and
# frame-set diff paths are driven through a REAL ``InMemoryVIGraph`` populated
# with synthetic ``GraphNode``s — no binary fixture, no licence entanglement.
# ``diff_uid`` reads these through the ordinary graph API (``top_level_nodes``/
# ``get_constants`` project the nodes exactly as a loaded VI would), and its
# tree-order pass now walks the graph natively via ``build_netlist_from_graph``
# (``get_operation_order``/``iter_nodes``/``get_graph_node``/``_graph``), so the
# fixture builds those same real structures rather than shimming a projected
# node list. Mirrors the real corpus case (JKI-VI-Tester build.vi, a Path constant
# edited in place at a stable UID).


def _real_graph(
    nodes: list,
    *,
    layout: Layout | None = None,
    vi_name: str = "vi",
) -> InMemoryVIGraph:
    """Build a minimal but REAL ``InMemoryVIGraph`` from synthetic graph nodes.

    Registers a ``VINode`` at ``vi_name`` plus every supplied child node into
    the same networkx ``_graph`` / ``_vi_nodes`` index the loader populates, so
    the full diff path — including ``build_netlist_from_graph``'s graph walk —
    reads real nodes. ``nodes`` may include structure children (``parent`` set):
    only ``parent is None`` nodes become the VI's top-level operations; each
    structure carries its own frame children in ``.children``.
    """
    graph = InMemoryVIGraph()
    g = graph._graph
    vi_node = VINode(id=vi_name, vi_path=vi_name, name=vi_name)
    g.add_node(vi_name, node=vi_node)
    uids: set[str] = {vi_name}
    top_level: list[str] = []
    for node in nodes:
        node.vi_path = vi_name
        g.add_node(node.id, node=node)
        uids.add(node.id)
        for t in node.terminals:
            graph._term_to_node[t.id] = node.id
        if node.parent is None:
            top_level.append(node.id)
    vi_node.children = sorted(top_level, key=_node_order_key)
    graph._vi_nodes[vi_name] = uids
    if layout is not None:
        graph._layouts[vi_name] = layout
    return graph


def _const(uid: str, value, underlying: str = "NumInt32") -> ConstantNode:
    return ConstantNode(
        id=f"vi::{uid}",
        vi_path="vi",
        value=value,
        lv_type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=underlying),
    )


class TestSelfDiffIsEmpty:
    """Reflexivity invariant: diffing a VI against an independent reload of the
    SAME bytes must yield an empty change-map. A metamorphic guard (no oracle
    needed) against phantom changes, unstable node ordering, and any hashseed
    nondeterminism in the matcher — it holds for every VI, so it's a free
    property test over the corpus. Wire changes (#10) are included: they're
    just entries in the same ``changes`` list, keyed on ``kind == "wire"``."""

    def _selfdiff(self, vi_path: Path, *, layout: bool = False):
        ga, na = _load(vi_path, layout=layout)
        gb, nb = _load(vi_path, layout=layout)  # 2nd, independent parse
        return diff_uid(ga, gb, na, nb)

    def test_daq_vi_self_diff_empty(self):
        assert self._selfdiff(VI_A).changes == []

    def test_easyxml_vi_self_diff_empty(self):
        assert self._selfdiff(VI_B).changes == []

    def test_self_diff_common_nodes_nonempty(self):
        # sanity: it's empty because everything MATCHED, not because nothing
        # was compared.
        cmap = self._selfdiff(VI_A)
        assert cmap.common_node_uids, "self-diff compared nothing — vacuous pass"

    def test_self_diff_with_layout_wires_empty(self):
        # With layout=True the wire-diff path also does terminal-center
        # lookups (bounds/bounds_before) -- exercise that against real geometry,
        # not just the no-layout stub path.
        cmap = self._selfdiff(VI_A, layout=True)
        assert cmap.changes == []
        assert [c for c in cmap.changes if c.kind == "wire"] == []


class TestModifiedConstant:
    def test_value_change_at_stable_uid_is_modified(self):
        ga = _real_graph(
            [_const("100", 5)],
            layout=Layout(node_bounds={"100": (5.0, 6.0, 7.0, 8.0)}),
        )
        gb = _real_graph(
            [_const("100", 10)],
            layout=Layout(node_bounds={"100": (1.0, 2.0, 3.0, 4.0)}),
        )
        cmap = diff_uid(ga, gb, "vi", "vi")
        assert len(cmap.changes) == 1
        c = cmap.changes[0]
        assert c.change == "modified"
        assert c.kind == "constant"
        assert c.uid == "100"
        # detail carries the old→new transition (JSON + --verbose text); the
        # viewer LIST omits it, but the data keeps it.
        assert c.detail == "5 → 10"
        # after bounds for the after-pane, before bounds for the before-pane
        assert c.bounds == (1.0, 2.0, 3.0, 4.0)
        assert c.bounds_before == (5.0, 6.0, 7.0, 8.0)

    def test_unchanged_value_is_no_change(self):
        ga = _real_graph([_const("100", 5)])
        gb = _real_graph([_const("100", 5)])
        assert diff_uid(ga, gb, "vi", "vi").changes == []

    def test_type_change_is_a_modification(self):
        # A constant keeps its UID across saves, so the same UID with a new
        # type is one modified constant.
        ga = _real_graph([_const("100", 5, "NumInt32")])
        gb = _real_graph([_const("100", "hi", "String")])
        (c,) = diff_uid(ga, gb, "vi", "vi").changes
        assert (c.uid, c.kind, c.change) == ("100", "constant", "modified")

    def test_string_detail_has_no_repr_quotes(self):
        # A string value change's detail shows the strings as-is (no repr quote
        # noise). The value lives in detail (JSON + --verbose); the viewer list
        # omits it, and the type label never carries the value.
        ga = _real_graph([_const("7", "old", "String")])
        gb = _real_graph([_const("7", "new", "String")])
        c = diff_uid(ga, gb, "vi", "vi").changes[0]
        assert c.change == "modified"
        assert c.kind == "constant"
        assert c.detail == "old → new"
        assert c.label == "String constant"


# ── Locality stamping: container_uid / location_after / location_before ─
#
# Every ElementChange records WHERE it lives: the innermost enclosing Case/
# stacked-Sequence structure (container_uid) and, for each version it is in,
# every frame it is inside (structure uid, frame position, shown value) --
# the position is what the SVG's ``<g class="lv-frame" data-path="...">``
# attribute addresses, so a viewer can find the rendered frame group.


class TestLocalityStamping:
    def test_node_inside_added_case_carries_its_container(self, vi_diff_pair):
        # run_base/run_head (see TestWireChanges' docstring for the full
        # anatomy): head wraps several existing nodes in a NEW case structure
        # (uid 3870). Node 4117 ("addSkipped.vi") is a genuinely NEW node
        # placed INSIDE that new case.
        ga, na = _load(vi_diff_pair.base, layout=True)
        gb, nb = _load(vi_diff_pair.head, layout=True)
        cmap = diff_uid(ga, gb, na, nb)

        by_uid = {c.uid: c for c in cmap.changes if c.kind == "node"}
        inside_new_case = by_uid["4117"]
        assert inside_new_case.container_uid == "3870"
        assert inside_new_case.location_after is not None
        leaf = inside_new_case.location_after[-1]
        assert (leaf.structure, leaf.values) == ("3870", ("True",))
        assert inside_new_case.location_before is None

        # A DIFFERENT added node (1065) sits in an existing, UNRELATED case
        # (753) -- not the new one -- proving container_uid is the actual
        # innermost enclosing structure, not just "some truthy value".
        elsewhere = by_uid["1065"]
        assert elsewhere.container_uid == "753"
        assert elsewhere.container_uid != inside_new_case.container_uid

    def test_top_level_change_has_no_container(self):
        # run_base/run_head happens to have every change nested inside some
        # case, so the "top-level" side of this property needs a different
        # real fixture: VI_A/VI_B (used throughout this file) diffs almost
        # entirely at the top level. "Tick Count (ms)" (509) is added at the
        # very top of VI_B's diagram, outside any structure.
        ga, na = _load(VI_A, layout=True)
        gb, nb = _load(VI_B, layout=True)
        cmap = diff_uid(ga, gb, na, nb)

        by_uid = {c.uid: c for c in cmap.changes if c.kind == "node"}
        top_level = by_uid["509"]
        assert top_level.label == "Tick Count (ms)"
        assert top_level.container_uid is None
        assert top_level.location_after == ()
        assert top_level.location_before is None

    def test_to_dict_serializes_locality_fields(self, vi_diff_pair):
        ga, na = _load(vi_diff_pair.base, layout=True)
        gb, nb = _load(vi_diff_pair.head, layout=True)
        d = diff_uid(ga, gb, na, nb).to_dict()

        entry = next(c for c in d["changes"] if c["uid"] == "4117")
        assert entry["container_uid"] == "3870"
        assert entry["location_after"][-1]["structure"] == "3870"
        assert entry["location_after"][-1]["value"] == ["True"]
        assert entry["location_before"] is None


# ── Frame set diff: added/removed/value-changed frames ──────────────────
#
# We cannot author .vi files (no LabVIEW), so these drive a synthetic
# CaseStructureNode/SequenceNode straight through diff_uid via a stub graph
# -- the lightest-weight route, mirroring TestModifiedConstant's _StubGraph
# pattern above.


class TestFrameSetChanges:
    def test_case_structure_frame_added_removed_and_value_changed(self):
        # One CaseStructureNode (uid "500"), matched across versions by its own
        # (common) uid, whose FRAME SET differs by exactly:
        #   - frame "1": base-only -> REMOVED
        #   - frame "2": present both sides, key-matched by FALLBACK (its
        #     CaseFrame.uid is None -- true of every real corpus case frame
        #     today, see _frame_key's docstring); selector_ranges gained a
        #     value (LabVIEW's "add value to this case") -> VALUE changed,
        #     "2 → 2, 3".
        #   - frame uid="900": present both sides, matched by its OWN real
        #     uid (LabVIEW's "make this the default case" -- selector_value
        #     AND is_default change while the frame's identity is preserved)
        #     -> VALUE changed, "2 → Default".
        #   - frame "4": head-only -> ADDED
        case_a = CaseStructureNode(
            id="vi::500",
            vi_path="vi",
            name="Case",
            node_type="caseStruct",
            frames=[
                CaseFrame(selector_value="1"),
                CaseFrame(
                    selector_value="2",
                    selector_ranges=[SelectorRange(start=2, end=2)],
                ),
                CaseFrame(uid="900", selector_value="2", is_default=False),
            ],
        )
        case_b = CaseStructureNode(
            id="vi::500",
            vi_path="vi",
            name="Case",
            node_type="caseStruct",
            frames=[
                CaseFrame(
                    selector_value="2",
                    selector_ranges=[
                        SelectorRange(start=2, end=2),
                        SelectorRange(start=3, end=3),
                    ],
                ),
                CaseFrame(uid="900", selector_value="Default", is_default=True),
                CaseFrame(selector_value="4"),
            ],
        )
        ga = _real_graph([case_a])
        gb = _real_graph([case_b])
        cmap = diff_uid(ga, gb, "vi", "vi")

        frame_changes = {c.uid: c for c in cmap.changes if c.kind in ("frame", "value")}
        assert set(frame_changes) == {"~1", "~2", "900", "~4"}

        removed = frame_changes["~1"]
        assert removed.kind == "frame"
        assert removed.change == "removed"
        assert removed.label == "1"
        assert removed.container_uid == "500"
        assert removed.location_before == (FrameStep("500", 0, ("1",)),)
        assert removed.location_after is None

        added = frame_changes["~4"]
        assert added.kind == "frame"
        assert added.change == "added"
        assert added.label == "4"
        assert added.container_uid == "500"
        assert added.location_after == (FrameStep("500", 2, ("4",)),)
        assert added.location_before is None

        value_by_fallback = frame_changes["~2"]
        assert value_by_fallback.kind == "value"
        assert value_by_fallback.change == "modified"
        assert value_by_fallback.detail == "2 → 2, 3"
        assert value_by_fallback.container_uid == "500"
        assert value_by_fallback.location_after == (FrameStep("500", 0, ("2", "3")),)
        assert value_by_fallback.location_before == (FrameStep("500", 1, ("2",)),)

        value_by_uid = frame_changes["900"]
        assert value_by_uid.kind == "value"
        assert value_by_uid.change == "modified"
        assert value_by_uid.detail == "2 → Default"
        assert value_by_uid.container_uid == "500"
        assert value_by_uid.location_after == (FrameStep("500", 1, ("Default",)),)
        assert value_by_uid.location_before == (FrameStep("500", 2, ("2",)),)
        # Frames 1 and 2 of the before version are frames 0 and 1 after.
        assert cmap.frame_pairs == [FramePairs("500", "500", [(1, 0), (2, 1)])]

    def test_unchanged_case_frame_set_has_no_frame_changes(self):
        case_a = CaseStructureNode(
            id="vi::500",
            vi_path="vi",
            name="Case",
            node_type="caseStruct",
            frames=[CaseFrame(selector_value="1"), CaseFrame(selector_value="2")],
        )
        case_b = CaseStructureNode(
            id="vi::500",
            vi_path="vi",
            name="Case",
            node_type="caseStruct",
            frames=[CaseFrame(selector_value="1"), CaseFrame(selector_value="2")],
        )
        ga = _real_graph([case_a])
        gb = _real_graph([case_b])
        cmap = diff_uid(ga, gb, "vi", "vi")
        assert [c for c in cmap.changes if c.kind in ("frame", "value")] == []

    def test_case_frame_value_rename_is_one_modification_via_content(self):
        # A case frame's selector value changes 1 -> 0 while its CONTENTS stay
        # (a node with a stable UID). CaseFrames carry no per-frame uid and are
        # keyed by value, so "1" and "0" don't key-match -- but they hold the
        # SAME node, so content-overlap pairs them into ONE value modification
        # ("1 -> 0"), NOT remove "1" + add "0". (The reality-grounded MainUI
        # 36:1->0 case; the shared node itself stays unchanged, not reported.)
        # The shared node lives in the frame as a real child graph node
        # (parent=the case uid, frame=the frame's position) — the SAME
        # containment construction.py stamps; _populate_frame_operations then
        # projects it back into the frame's operations for the content-overlap
        # matcher. A fresh node per side (same uid) so the two graphs don't
        # share mutable frame state.
        def _add_child():
            return PrimitiveNode(
                id="vi::700",
                vi_path="vi",
                name="Add",
                node_type="prim",
                parent="vi::500",
            )

        node_a = _add_child()
        node_a.frame = "0"
        case_a = CaseStructureNode(
            id="vi::500",
            vi_path="vi",
            name="Case",
            node_type="caseStruct",
            frames=[CaseFrame(selector_value="1")],
            children=["vi::700"],
        )
        node_b = _add_child()
        node_b.frame = "0"
        case_b = CaseStructureNode(
            id="vi::500",
            vi_path="vi",
            name="Case",
            node_type="caseStruct",
            frames=[CaseFrame(selector_value="0")],
            children=["vi::700"],
        )
        cmap = diff_uid(
            _real_graph([case_a, node_a]),
            _real_graph([case_b, node_b]),
            "vi",
            "vi",
        )
        fc = [c for c in cmap.changes if c.kind in ("frame", "value")]
        assert len(fc) == 1, [(c.kind, c.change, c.label) for c in fc]
        c = fc[0]
        assert (c.kind, c.change) == ("value", "modified")
        assert c.detail == "1 → 0"
        assert c.container_uid == "500"
        # Each side's location names the frame by its own value; the viewer
        # drives each pane from its own side so both reveal the frame.
        assert c.location_after == (FrameStep("500", 0, ("0",)),)
        assert c.location_before == (FrameStep("500", 0, ("1",)),)
        assert cmap.frame_pairs == [FramePairs("500", "500", [(0, 0)])]

    def test_stacked_sequence_frame_reorder_by_real_uid(self):
        # SequenceFrame DOES get a real, stable uid from the parser (see
        # parser/nodes/sequence.py) -- unlike CaseFrame. A stacked sequence
        # (node_type != "flatSequence") is INTERACTIVE (render/scene.py wraps
        # it in a togglable lv-frame group), so its frame changes extend the
        # location with their own step.
        # A stacked sequence's real parser class is "seq"/"sequence" (is_flat
        # False), NOT "flatSequence" — that's what makes it interactive
        # (_is_interactive_struct: a SequenceNode with node_type !=
        # "flatSequence").
        seq_a = SequenceNode(
            id="vi::700",
            vi_path="vi",
            name="Sequence",
            node_type="seq",
            sequence_kind=SequenceKind.STACKED,
            frames=[
                SequenceFrame(uid="10", index=0),
                SequenceFrame(uid="11", index=1),
            ],
        )
        seq_b = SequenceNode(
            id="vi::700",
            vi_path="vi",
            name="Sequence",
            node_type="seq",
            sequence_kind=SequenceKind.STACKED,
            frames=[
                SequenceFrame(uid="11", index=0),
                SequenceFrame(uid="12", index=1),
            ],
        )
        ga = _real_graph([seq_a])
        gb = _real_graph([seq_b])
        cmap = diff_uid(ga, gb, "vi", "vi")

        frame_changes = {c.uid: c for c in cmap.changes if c.kind in ("frame", "value")}
        assert set(frame_changes) == {"10", "11", "12"}
        assert frame_changes["10"].kind == "frame"
        assert frame_changes["10"].change == "removed"
        assert frame_changes["12"].kind == "frame"
        assert frame_changes["12"].change == "added"

        reordered = frame_changes["11"]
        assert reordered.kind == "value"
        assert reordered.change == "modified"
        assert reordered.detail == "1 → 0"
        assert reordered.container_uid == "700"
        assert reordered.location_after == (FrameStep("700", 0, ("0",)),)
        assert reordered.location_before == (FrameStep("700", 1, ("1",)),)

    def test_flat_sequence_frame_change_gets_no_new_location_step(self):
        # A FLAT sequence shows every frame simultaneously (film-strip) --
        # never hidden -- so render/scene.py never wraps it in a togglable
        # lv-frame group (_is_interactive_struct is False for it). Its frame
        # changes still get a real container_uid (the structure exists) but
        # must NOT gain a location step nothing in the SVG would match.
        seq_a = SequenceNode(
            id="vi::800",
            vi_path="vi",
            name="Flat Sequence",
            node_type="flatSequence",
            sequence_kind=SequenceKind.FLAT,
            frames=[SequenceFrame(uid="20", index=0)],
        )
        seq_b = SequenceNode(
            id="vi::800",
            vi_path="vi",
            name="Flat Sequence",
            node_type="flatSequence",
            sequence_kind=SequenceKind.FLAT,
            frames=[
                SequenceFrame(uid="20", index=0),
                SequenceFrame(uid="21", index=1),
            ],
        )
        ga = _real_graph([seq_a])
        gb = _real_graph([seq_b])
        cmap = diff_uid(ga, gb, "vi", "vi")

        frame_changes = [c for c in cmap.changes if c.kind in ("frame", "value")]
        assert len(frame_changes) == 1
        added = frame_changes[0]
        assert added.uid == "21"
        assert added.change == "added"
        assert added.container_uid == "800"
        assert added.location_after == ()  # non-interactive: no new step
        assert added.location_before is None


# ── Wire endpoint diff (#10) ────────────────────────────────────────────


class TestWireChanges:
    """run.vi base/head is a real corpus pair (see ``vi_diff_pair`` in conftest) whose
    VALIDATED residual (matching .tmp/probe_wirediff.py's 13->2->1 pressure
    test) is EXACTLY ONE genuine wire change. A "Not" primitive (node 1781)
    has, in base, its input fed by a "Bundle/Unbundle By Name" node (1489,
    matched/unchanged across versions); in head, a NEW "Bundle/Unbundle By
    Name" (1065, genuinely added) feeds it instead. Node-attribution already
    reports 1065 as added, so this is the pure "removed" story of 1781 losing
    its one real (unchanged-node) producer -- anchored on 1781's sole input
    terminal, heap uid 1820 (task #10: "anchor on the sink terminal").

    Everything else is an ENCLOSURE artifact suppressed by the three sieves:
    5 sinks (addError.vi 1314/1317/1326, Clear All Errors 1684, addSuccess.vi
    1821) merely wrapped in the new case 3870, plus a bogus identical-source
    rewire on sink 936 -- all dropped by the containment sieve. If this test
    ever sees > 1 wire change, a sieve has regressed and enclosure noise is
    leaking (founding law: wrapping unchanged nodes in a new structure is NOT
    a change)."""

    def test_run_vi_residual_is_exactly_one_removal(self, vi_diff_pair):
        ga, na = _load(vi_diff_pair.base, layout=True)
        gb, nb = _load(vi_diff_pair.head, layout=True)
        cmap = diff_uid(ga, gb, na, nb)

        wire_changes = [c for c in cmap.changes if c.kind == "wire"]
        assert len(wire_changes) == 1, (
            f"expected exactly one wire change (enclosure noise must be "
            f"suppressed), got {[(c.uid, c.change, c.detail) for c in wire_changes]}"
        )
        change = wire_changes[0]
        assert change.uid == "1820"
        assert change.kind == "wire"
        assert change.change == "removed"
        assert change.label == "x"
        # The lost producer (1489) is an nMux (Bundle/Unbundle By Name)
        # output -- the detail is its resolved FIELD name ("isSkipped",
        # stamped from the VI's own embedded class private-data snapshot;
        # this pair loads with LoadMode.NONE, no search path, so the owning
        # class itself never resolves via dep_graph -- see
        # op_walk.stamp_nmux_lane_names), not the generic node name.
        assert change.detail == "← isSkipped"
        # deleted wire -> both anchors come from the BEFORE layout: the sink it
        # used to reach (bounds) and the source it lost (bounds_before).
        assert change.bounds is not None
        assert change.bounds_before is not None

    def test_run_vi_removed_wire_endpoints_translated_to_other_pane(self, vi_diff_pair):
        # The viewer's revealFrame(c) needs to open the case frame in the
        # OTHER (head/after) pane that contains this removed wire's
        # surviving endpoint -- its own location only ever addresses the
        # BASE pane it lives in. ``endpoints`` carries the wire's source +
        # sink node uids, resolved as they'd appear in HEAD's SVG:
        #   - sink (the "Not" node, uid 1781) keeps the SAME uid in both
        #     versions (a common/identical uid needs no translation).
        #   - source (the "Bundle/Unbundle By Name" node, base uid 1489) got
        #     a NEW uid in head (it's fuzzy-matched, not identical), so it
        #     translates through the same exact/fuzzy match map _match_elements
        #     computed for node identity -- to head uid 5207.
        ga, na = _load(vi_diff_pair.base, layout=True)
        gb, nb = _load(vi_diff_pair.head, layout=True)
        cmap = diff_uid(ga, gb, na, nb)
        change = [c for c in cmap.changes if c.kind == "wire"][0]

        assert change.change == "removed"
        assert change.endpoints == ["5207", "1781"]

        # survives JSON-ready serialization verbatim.
        d = cmap.to_dict()
        wire_dict = next(c for c in d["changes"] if c["uid"] == "1820")
        assert wire_dict["endpoints"] == ["5207", "1781"]

    def test_run_vi_removed_wire_has_faithful_path(self, vi_diff_pair):
        # Increment 2a: the removed wire carries the FAITHFUL drawn polyline
        # (source center -> recorded bends -> sink center), from the BEFORE
        # layout (the version the removed wire lives in). path_before is None
        # (only "modified" wires carry an old-routing polyline).
        ga, na = _load(vi_diff_pair.base, layout=True)
        gb, nb = _load(vi_diff_pair.head, layout=True)
        change = [c for c in diff_uid(ga, gb, na, nb).changes if c.kind == "wire"][0]

        assert change.path is not None
        assert len(change.path) >= 2
        # exact faithful routing for sink 1820 (verified via wire_by_uid):
        # source center -> two bends -> sink center.
        assert change.path == [
            (1430.0, 507.5),
            (1414.0, 507.5),
            (1414.0, 707.0),
            (1906.5, 707.0),
        ]
        assert change.path[0] == (1430.0, 507.5)  # source-terminal center
        assert change.path[-1] == (1906.5, 707.0)  # sink-terminal center
        assert change.path_before is None

        # the new geometry survives JSON-ready serialization (lists, not tuples)
        d = diff_uid(ga, gb, na, nb).to_dict()
        wire_dict = next(c for c in d["changes"] if c["uid"] == "1820")
        assert wire_dict["path"] == [
            [1430.0, 507.5],
            [1414.0, 507.5],
            [1414.0, 707.0],
            [1906.5, 707.0],
        ]
        assert wire_dict["path_before"] is None

    def test_run_vi_added_node_has_chain_paths(self, vi_diff_pair):
        # Increment 2a: an added node carries its wire "chain" — the polylines
        # of every wire incident to it — so the viewer draws them in its color.
        ga, na = _load(vi_diff_pair.base, layout=True)
        gb, nb = _load(vi_diff_pair.head, layout=True)
        cmap = diff_uid(ga, gb, na, nb)

        added_nodes = [
            c for c in cmap.changes if c.kind == "node" and c.change == "added"
        ]
        assert added_nodes, "expected added nodes on the run.vi pair"
        with_chains = [c for c in added_nodes if c.chain_paths]
        assert with_chains, "at least one added node must carry chain_paths"
        for c in with_chains:
            assert c.chain_paths is not None
            for poly in c.chain_paths:
                assert len(poly) >= 2  # every chain wire is a real polyline

    def test_structure_change_has_no_chain_paths(self, vi_diff_pair):
        # #27: chain_paths is a NODE's incident-wire geometry; a structure's
        # "chain" would be every wire nested inside it -- noise in the map and
        # never used for a structure highlight. So a structure change carries
        # None even WITH layout (test_no_layout_means_no_paths only covers the
        # no-geometry case). run_base->run_head adds a Case structure (uid 3870).
        ga, na = _load(vi_diff_pair.base, layout=True)
        gb, nb = _load(vi_diff_pair.head, layout=True)
        cmap = diff_uid(ga, gb, na, nb)
        structs = [c for c in cmap.changes if c.kind == "structure"]
        assert structs, "expected a structure change on the run.vi pair"
        for c in structs:
            assert c.chain_paths is None

    def test_no_layout_means_no_paths(self, vi_diff_pair):
        # Without layout=True there is no geometry, so no path/chain overlay.
        ga, na = _load(vi_diff_pair.base)
        gb, nb = _load(vi_diff_pair.head)
        cmap = diff_uid(ga, gb, na, nb)
        for c in cmap.changes:
            assert c.path is None
            assert c.path_before is None
            assert c.chain_paths is None


class TestConnectorPaneRequalification:
    """The VI's own connector-pane/self node id is the qualified-name STRING
    itself (not "{vi}::{uid}"), which can flip on library requalification
    (e.g. "…lvlib:Foo.vi" -> "Foo.vi"). Naively that breaks cross-version
    identity for every wire touching the connector pane (every FP-terminal
    wire looks like a rewire). Before the fix this real pair floods 8/+8
    phantom wire changes; after the fix (canonicalizing the self node to a
    fixed sentinel), it must be exactly 0."""

    REPO = str(SAMPLES_ROOT / "JKI-VI-Tester")
    FILE_PATH = "source/Project API/Launch VI Tester.vi"
    BASE_REF = "92be264"
    HEAD_REF = "5bc7205"

    def _extract(self, tmp_path: Path, ref: str, out_name: str) -> Path:
        result = subprocess.run(
            ["git", "-C", self.REPO, "show", f"{ref}:{self.FILE_PATH}"],
            capture_output=True,
        )
        if result.returncode != 0:
            pytest.skip(f"commit {ref} not in the local {self.REPO} clone")
        out = tmp_path / out_name
        out.write_bytes(result.stdout)
        return out

    def test_requalification_produces_zero_wire_changes(self, tmp_path: Path):
        base_vi = self._extract(tmp_path, self.BASE_REF, "cp_base.vi")
        head_vi = self._extract(tmp_path, self.HEAD_REF, "cp_head.vi")
        ga, na = _load(base_vi, layout=True)
        gb, nb = _load(head_vi, layout=True)
        cmap = diff_uid(ga, gb, na, nb)

        wire_changes = [c for c in cmap.changes if c.kind == "wire"]
        assert wire_changes == []


class TestDisableStructureInnerChange:
    """A change INSIDE a Diagram/Conditional-Disable structure's frame must be
    reported by the diff, exactly as the netlist renders that body. A disable
    structure carries its body in its frames (like a case), so
    ``_collect_elements`` has to recurse frames for it, not just ``inner_nodes``.
    Regression guard for the diff/netlist disagreement fixed by adding
    ``DisableStructureNode`` to the frame-recursion branch."""

    def _xml(self, extra_inner: str) -> str:
        return f"""<?xml version='1.0' encoding='utf-8'?>
<SL__rootObject class="oHExt" uid="1">
  <root class="diag" uid="2">
    <zPlaneList>
      <SL__arrayElement class="commentNode" uid="100">
        <termList></termList>
        <diagramList>
          <SL__arrayElement class="diag" uid="110">
            <nodeList>
              <SL__arrayElement class="prim" uid="200">
                <primResID>1</primResID>
                <termList></termList>
              </SL__arrayElement>
              {extra_inner}
            </nodeList>
          </SL__arrayElement>
          <SL__arrayElement class="diag" uid="111">
            <nodeList></nodeList>
          </SL__arrayElement>
        </diagramList>
        <selString class="selLabel">
          <textRec class="textHair"><text>" Disabled "</text></textRec>
        </selString>
        <activeDiag>01</activeDiag>
      </SL__arrayElement>
    </zPlaneList>
  </root>
</SL__rootObject>
"""

    def _load_xml(
        self, tmp_path: Path, text: str, name: str
    ) -> tuple[
        InMemoryVIGraph,
        str,
    ]:
        p = tmp_path / f"{name}_BDHb.xml"
        p.write_text(text, encoding="utf-8")
        graph = InMemoryVIGraph()
        graph.load_vi(str(p))
        return graph, graph.list_vis()[0]

    def test_inner_added_node_is_reported(self, tmp_path: Path):
        extra = (
            '<SL__arrayElement class="prim" uid="201">'
            "<primResID>2</primResID><termList></termList></SL__arrayElement>"
        )
        ga, na = self._load_xml(tmp_path, self._xml(""), "DisA")
        gb, nb = self._load_xml(tmp_path, self._xml(extra), "DisB")

        cmap = diff_uid(ga, gb, na, nb)
        added = [c for c in cmap.changes if c.change == "added"]
        # The node lives only in the disable structure's enabled frame; it is
        # collected (and reported) only because the diff recurses disable frames.
        assert any(c.uid == "201" for c in added)
        assert "unknown_primitive_2" in format_diff(ga, gb, na, nb)


# Two versions of the measurement-plugin-labview "Add Library To Project.vi"
# (Apache-2.0) in the samples cache: the AFTER adds a "project ref out"
# indicator, removes the "Helper?" control, and lowercases three control
# captions — the real diff that exposed the terminal-blind gap.
_ADD_LIB_REPO = SAMPLES_ROOT.joinpath("measurement-plugin-labview")
_ADD_LIB_PATH = "Source/Generator/_Editor/Add Library To Project.vi"
_ADD_LIB_BEFORE = "9db7e1bf"
_ADD_LIB_AFTER = "47feaf2a"


class TestFPTerminalChanges:
    """A VI's own FP controls/indicators (``FPTerminal``s on the VINode, not
    operations) are diffed as ``kind="terminal"`` changes — add/remove/retype/
    rename — correlated across versions by front-panel DCO uid then name. Before
    this, an added/removed control was invisible (only its wire showed)."""

    def _checkout(self, tmp_path: Path, ref: str, tag: str) -> Path:
        if not (_ADD_LIB_REPO / ".git").exists():
            pytest.skip("measurement-plugin-labview sample repo not present")
        blob = subprocess.run(
            ["git", "-C", str(_ADD_LIB_REPO), "show", f"{ref}:{_ADD_LIB_PATH}"],
            capture_output=True,
        )
        if blob.returncode != 0 or not blob.stdout:
            pytest.skip(f"ref {ref} unavailable in sample repo")
        p = tmp_path / f"{tag}.vi"
        p.write_bytes(blob.stdout)
        return p

    def test_add_remove_rename_are_terminal_changes(self, tmp_path: Path):
        ga, na = _load(self._checkout(tmp_path, _ADD_LIB_BEFORE, "before"), layout=True)
        gb, nb = _load(self._checkout(tmp_path, _ADD_LIB_AFTER, "after"), layout=True)
        cmap = diff_uid(ga, gb, na, nb)
        terms = [c for c in cmap.changes if c.kind == "terminal"]
        by = {(c.change, c.label) for c in terms}

        # The added indicator that was previously invisible — with real bounds so
        # the viewer can draw its highlight box.
        added_ind = [c for c in terms if c.change == "added"]
        assert len(added_ind) == 1
        assert added_ind[0].label == "project ref out"
        assert added_ind[0].element == "indicator"
        assert added_ind[0].bounds is not None
        # The terminal OWNS its incident wire (drawn as its chain, in the
        # terminal's colour) — so it carries chain_paths AND that wire is NOT
        # ALSO reported as a separate "wire" change (don't-describe-twice, same
        # as an added node/constant).
        assert added_ind[0].chain_paths
        assert not any(
            c.kind == "wire" and c.label == "project ref out" for c in cmap.changes
        )

        # The removed control (also previously invisible).
        assert ("removed", "Helper?") in by

        # The three case-only caption edits are RENAMES (uid-correlated), not
        # six add/removes — the whole reason for uid-first matching.
        renames = [
            c
            for c in terms
            if c.change == "modified" and RenderView.BLOCK_DIAGRAM in c.pictures
        ]
        assert len(renames) == 3
        assert all(
            c.element == "control" and " → " in (c.detail or "") for c in renames
        )
        assert {"project ref", "library path", "new library name"} == {
            c.label for c in renames
        }


class TestWireEndpointStability:
    """A wire change is only reported between two STABLE operation boundaries.
    If either contracted endpoint is an added/removed node, a constant, or a
    tunnel/non-operation node (not in the wire diff's ``unchanged`` set), the
    wire is that element's own story and is suppressed — it must not surface as a
    standalone (and often mis-paired, floating) wire change. Regression guard for
    a wire-suppression rewrite that keyed on added/removed *owners* instead of
    endpoint STABILITY, so tunnel-fed inputs to unchanged nodes leaked as bogus
    'modified'/'added' wires (DCAF input.vi: a Bundle-By-Name whose feed threads
    added case tunnels)."""

    REPO = str(SAMPLES_ROOT / "DCAF-DAQModule")
    FILE_PATH = "source/module/execution/input.vi"
    BASE_REF = "66fbafd5"
    HEAD_REF = "38b8a1d6"

    def _extract(self, tmp_path: Path, ref: str, name: str) -> Path:
        if not (Path(self.REPO) / ".git").exists():
            pytest.skip("DCAF-DAQModule sample repo not present")
        r = subprocess.run(
            ["git", "-C", self.REPO, "show", f"{ref}:{self.FILE_PATH}"],
            capture_output=True,
        )
        if r.returncode != 0 or not r.stdout:
            pytest.skip(f"ref {ref} unavailable")
        p = tmp_path / name
        p.write_bytes(r.stdout)
        return p

    def test_tunnel_fed_wires_not_reported(self, tmp_path: Path):
        ga, na = _load(self._extract(tmp_path, self.BASE_REF, "in_a.vi"), layout=True)
        gb, nb = _load(self._extract(tmp_path, self.HEAD_REF, "in_b.vi"), layout=True)
        cmap = diff_uid(ga, gb, na, nb)
        wires = [c for c in cmap.changes if c.kind == "wire"]
        # The ONLY genuine wire change is the removed "In Place Element"; the
        # tunnel-fed Bundle-By-Name inputs must NOT appear.
        assert [c.change for c in wires] == ["removed"]
        assert not any(c.label == "Bundle By Name" for c in wires)


class TestNodeTerminalSetChanges:
    """A MATCHED node whose own terminal SET changed — an Unbundle-By-Name
    reading fewer fields, an Invoke node losing params, a subVI whose connector
    pane changed — is reported as a node 'modified' with the field/param delta
    (not left invisible-but-for-its-wires). Correlated by (direction, index), so
    a pure rename/retype at a stable position is NOT flagged (no class-rename
    noise). The new/gone terminals' wires fold into the node's story."""

    REPO = str(SAMPLES_ROOT / "JKI-VI-Tester")
    FILE_PATH = "source/Classes/TestSuite/private/CallTestSuiteMethod.vi"
    BASE_REF = "653ea099"
    HEAD_REF = "16be6852"

    def _extract(self, tmp_path: Path, ref: str, name: str) -> Path:
        if not (Path(self.REPO) / ".git").exists():
            pytest.skip("JKI-VI-Tester sample repo not present")
        r = subprocess.run(
            ["git", "-C", self.REPO, "show", f"{ref}:{self.FILE_PATH}"],
            capture_output=True,
        )
        if r.returncode != 0 or not r.stdout:
            pytest.skip(f"ref {ref} unavailable")
        p = tmp_path / name
        p.write_bytes(r.stdout)
        return p

    def test_variadic_node_terminal_delta(self, tmp_path: Path):
        ga, na = _load(self._extract(tmp_path, self.BASE_REF, "cts_a.vi"), layout=True)
        gb, nb = _load(self._extract(tmp_path, self.HEAD_REF, "cts_b.vi"), layout=True)
        cmap = diff_uid(ga, gb, na, nb)
        node_mods = [
            c for c in cmap.changes if c.kind == "node" and c.change == "modified"
        ]
        by_label = {c.label: c for c in node_mods}
        # The Unbundle-By-Name (nMux) that dropped a field is a node 'modified'
        # with a "-<terminal>" delta — previously invisible except via wires.
        assert "Unbundle By Name" in by_label
        assert (by_label["Unbundle By Name"].detail or "").startswith("-")
        # An Invoke node that lost params is flagged too.
        assert "Invoke Node" in by_label
        # Every node-modified carries real bounds (drawable highlight) and is a
        # genuine set change (a non-empty +/- delta), never a bare rename.
        for c in node_mods:
            assert c.bounds is not None
            assert c.detail and ("+" in c.detail or "-" in c.detail)


class TestSelectContractionPhantom:
    """CONTRACTION-PHANTOM guard (general, over any structure a wire is contracted
    through -- case/loop/sequence/event/disable/IPES/Select -- not just Select).

    A sink DOWNSTREAM of a contractible structure gets its effective source
    traced PAST that structure to whatever feeds it. JKI build.vi inserts a SECOND
    'Build Array' between the original one and a Select (the path also crosses the
    For-Loop); that flips the traced-through source (426 -> the added 1268), which
    used to fabricate a phantom 'removed wire' on the input of 'Build Application
    from Build File' -- a sink fed, unchanged, by the For-Loop tunnels. The guard
    in _wire_changes suppresses exactly this: an add/remove that exists ONLY
    because the OTHER endpoint was nulled (its source became an added/removed
    node) AND the surviving endpoint reaches the sink through a structure
    (non-empty ``crossed``). It leaves untouched a genuine change whose survivor
    is DIRECTLY wired (empty ``crossed`` -- the run.vi residual, TestWireChanges)
    and a REAL deletion where the other endpoint was genuinely absent, not nulled
    (the DCAF removal, TestWireEndpointStability). So build.vi's diff is purely
    the inserted node + its constants -- NO wire change."""

    REPO = str(SAMPLES_ROOT / "JKI-VI-Tester")
    FILE_PATH = "source/build.vi"
    BASE_REF = "fc14e943"
    HEAD_REF = "c38cb98a"

    def _extract(self, tmp_path: Path, ref: str, name: str) -> Path:
        if not (Path(self.REPO) / ".git").exists():
            pytest.skip("JKI-VI-Tester sample repo not present")
        r = subprocess.run(
            ["git", "-C", self.REPO, "show", f"{ref}:{self.FILE_PATH}"],
            capture_output=True,
        )
        if r.returncode != 0 or not r.stdout:
            pytest.skip(f"ref {ref} unavailable")
        p = tmp_path / name
        p.write_bytes(r.stdout)
        return p

    def test_no_phantom_wire_through_select(self, tmp_path: Path):
        ga, na = _load(
            self._extract(tmp_path, self.BASE_REF, "build_a.vi"), layout=True
        )
        gb, nb = _load(
            self._extract(tmp_path, self.HEAD_REF, "build_b.vi"), layout=True
        )
        cmap = diff_uid(ga, gb, na, nb)
        wires = [c for c in cmap.changes if c.kind == "wire"]
        assert wires == [], (
            "expected no wire changes (select-contraction phantom suppressed), "
            f"got {[(c.uid, c.change, c.label) for c in wires]}"
        )
        # The real edit is still reported: the inserted 'Build Array', the new
        # 'Build Path' nodes, and their 'Path constant's.
        added = {(c.kind, c.label) for c in cmap.changes if c.change == "added"}
        assert ("node", "Build Array") in added
        assert ("node", "Build Path") in added
        assert ("constant", "Path constant") in added


def test_operation_display_name_qualifies_by_ownership_chain():
    """``GraphNode.display_name`` reads the class-qualified label when the
    node carries an ownership chain (its own / its callee's ``<LIBN>``), else
    the bare name. DISPLAY only — identity/resolution is unaffected.
    ``_elem_label`` uses it so two classes' same-named methods are distinct
    in the diff."""
    qualified = VINode(
        id="V::1",
        vi_path="V::1",
        name="run.vi",
        owning_libraries=["Foo.lvlib", "Bar.lvclass"],
    )
    assert qualified.display_name == "Foo.lvlib:Bar.lvclass:run.vi"
    bare = VINode(id="V::2", vi_path="V::2", name="run.vi")
    assert bare.display_name == "run.vi"


class TestQualifiedSubVINames:
    """A SubVI-CALL op carries its CALLEE's ownership chain — copied from the
    callee's own ``<LIBN>`` when the callee resolves — so its diff/netlist/
    describe label reads ``…lvclass:method``. Self-described (no class load), and
    the op's own ``name`` (resolution-facing) stays BARE."""

    SAMPLE = SAMPLES_ROOT.joinpath(
        "measurement-plugin-labview/Source/Runtime/"
        "Measurements/Measure Call Context/Reserve Sessions.vi"
    )
    SEARCH = SAMPLES_ROOT.joinpath("measurement-plugin-labview/Source")

    def test_subvi_call_op_carries_class_qualified_display_name(self):
        if not self.SAMPLE.exists():
            pytest.skip("measurement sample not present")
        g = InMemoryVIGraph()
        g.load_vi(str(self.SAMPLE), mode=LoadMode.MINIMAL)
        vn = vi_key(g, self.SAMPLE.name)
        calls = [
            op
            for op in g.top_level_nodes(vn)
            if op.node_type
            and ("iUse" in op.node_type or op.node_type in ("dynIUse", "polyIUse"))
        ]
        qualified = [op for op in calls if ".lvclass:" in op.display_name]
        assert qualified, "expected a class-qualified subVI call display_name"
        for op in qualified:
            assert op.name and op.display_name.endswith(op.name)  # ends in the leaf
            assert ".lvclass" not in (op.name or "")  # bare name unqualified


# ── Conditional loop output tunnels ──────────────────────────────────────

_FORCE_UNLOAD_VI = SAMPLES_ROOT.joinpath(
    "actor-framework/Tooling/Force Icon Editor to Unload.vi"
)
_CONFIG_VI = SAMPLES_ROOT.joinpath("DCAF-DAQModule/source/testing/Config.vi")


def _without_conditional(graph: InMemoryVIGraph, vi: str) -> None:
    """Turn every Conditional loop tunnel back into a plain one, in memory:
    clear the flag and delete the wire into its condition terminal -- the
    "before" side of a user setting Conditional and wiring the condition."""
    for node in graph.iter_nodes(vi):
        for t in node.terminals:
            if not isinstance(t, TunnelTerminal) or t.condition_terminal is None:
                continue
            condition = t.condition_terminal
            t.conditional = False
            t.condition_terminal = None
            graph._graph.remove_edges_from(
                [
                    (u, v, k)
                    for u, v, k, d in graph._graph.edges(keys=True, data=True)
                    if d.get("dest") is not None and d["dest"].terminal_id == condition
                ]
            )


def test_setting_conditional_is_one_tunnel_change_naming_its_condition():
    """Setting Conditional on a loop output tunnel and wiring its condition is
    ONE change on that tunnel -- the kind transition plus the wire now driving
    the condition -- not a separate stray wire into the loop."""
    ga, va = _load(_FORCE_UNLOAD_VI, layout=True)
    gb, vb = _load(_FORCE_UNLOAD_VI, layout=True)
    _without_conditional(ga, va)

    changes = diff_uid(ga, gb, va, vb).changes
    assert [(c.kind, c.change, c.element, c.detail) for c in changes] == [
        (
            "tunnel",
            "modified",
            "conditional last value tunnel",
            "last value tunnel → conditional last value tunnel, condition ← .not. x?",
        )
    ]
    assert changes[0].bounds is not None
    text = format_diff(ga, gb, va, vb)
    assert (
        "▪ conditional last value tunnel: "
        "last value tunnel -> conditional last value tunnel, condition = .not. x?"
    ) in text


def test_condition_wired_from_a_constant_is_named_by_the_constant():
    """Config.vi wires one Boolean constant into both tunnels' condition
    terminals; the change names that constant, never ``unwired``."""
    ga, va = _load(_CONFIG_VI, layout=True)
    gb, vb = _load(_CONFIG_VI, layout=True)
    _without_conditional(ga, va)

    changes = diff_uid(ga, gb, va, vb).changes
    assert [(c.change, c.detail) for c in changes] == [
        (
            "modified",
            "indexing tunnel → conditional indexing tunnel, condition ← True",
        )
    ] * 2


def test_unchanged_conditional_tunnel_reports_nothing():
    ga, va = _load(_FORCE_UNLOAD_VI, layout=True)
    gb, vb = _load(_FORCE_UNLOAD_VI, layout=True)
    assert diff_uid(ga, gb, va, vb).changes == []


class TestConstantTypeChange:
    """A cluster constant keeps its type across saves: in Build VI Tester Project
    Provider.vi, constant 890 is an error cluster in both versions (the saved
    cluster constant's display object nests its first field, a Boolean, ahead of
    the constant's own type), so it is not a change."""

    REPO = str(SAMPLES_ROOT / "JKI-VI-Tester")
    FILE_PATH = "source/LabVIEW Project Plugin/Build VI Tester Project Provider.vi"
    HEAD_REF = "83bdadf"
    BASE_REF = "83bdadf~1"

    def _extract(self, tmp_path: Path, ref: str, name: str) -> Path:
        if not (Path(self.REPO) / ".git").exists():
            pytest.skip("JKI-VI-Tester sample repo not present")
        r = subprocess.run(
            ["git", "-C", self.REPO, "show", f"{ref}:{self.FILE_PATH}"],
            capture_output=True,
        )
        if r.returncode != 0 or not r.stdout:
            pytest.skip(f"ref {ref} unavailable")
        p = tmp_path / name
        p.write_bytes(r.stdout)
        return p

    def test_the_cluster_constant_is_not_reported(self, tmp_path: Path):
        ga, na = _load(self._extract(tmp_path, self.BASE_REF, "a.vi"), layout=False)
        gb, nb = _load(self._extract(tmp_path, self.HEAD_REF, "b.vi"), layout=False)
        cmap = diff_uid(ga, gb, na, nb)
        assert [c for c in cmap.changes if c.uid == "890"] == []
        assert [c["uid"] for c in cmap.to_dict()["changes"]].count("890") == 0
