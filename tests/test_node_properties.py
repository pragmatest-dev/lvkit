"""Tests for the three decoded loop/tunnel node properties (vi-node-properties
branch): tunnel aggregation mode (``Tunnel.mode``), shift-register
init/stacked-depth (``Tunnel.sr_initialized`` / ``Tunnel.sr_stack_depth``),
and for-loop parallelism (``LoopNode.parallel`` /
``.parallel_static_workers``).

Corpus-backed, mirroring the ``InMemoryVIGraph().load_vi(...)`` pattern in
test_vi_properties.py: every VI here is the SAME example cited in the parsed
XML while building this feature, spot-checked against the raw ``*_BDHb.xml``
directly (grep/ElementTree) before writing these assertions. Corpus tests
skip (not fail) when the sample isn't present on disk.

One synthetic-XML unit test (``TestLpTunModeSynthetic``) covers PASSTHROUGH,
which has no maintainer-cited corpus example -- ``extract_tunnel_mapping``
exercised directly against a hand-built ``dco`` element, same pattern as
``TestParseLvsrProperties`` in test_vi_properties.py.
"""

from __future__ import annotations

import re
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.describe import describe_vi
from lvkit.graph.loading import LoadMode
from lvkit.graph.models import AnyGraphNode, LoopNode
from lvkit.graph.netlist import build_netlist_from_graph, netlist_to_dict
from lvkit.models import Tunnel, TunnelMode
from lvkit.parser.nodes.base import extract_tunnel_mapping
from lvkit.parser.nodes.loop import extract_loops
from lvkit.render.backend import SvgBackend
from lvkit.render.draw import _draw_border_terminal
from lvkit.render.scene import RenderBorderTerminal, _structure_borders
from lvkit.render.style import DEFAULT_THEME
from tests.helpers import vi_key
from tests.samples import SAMPLES_ROOT

# ---------------------------------------------------------------------------
# Corpus VI paths (all under .lvkit/cache/samples/, verified against the
# extracted *_BDHb.xml before writing the assertions below)
# ---------------------------------------------------------------------------

BUILD_VI = SAMPLES_ROOT.joinpath("JKI-VI-Tester/source/build.vi")
RUN_DIFF_VI = SAMPLES_ROOT.joinpath(
    "measurement-plugin-labview/Source/Tools/run_diff.vi"
)
CREATE_TEST_CONFIG_VI = SAMPLES_ROOT.joinpath(
    "DCAF-DAQModule/source/testing/Create Test Configuration.vi"
)
CONFIG_VI = SAMPLES_ROOT.joinpath("DCAF-DAQModule/source/testing/Config.vi")
FORCE_UNLOAD_VI = SAMPLES_ROOT.joinpath(
    "actor-framework/Tooling/Force Icon Editor to Unload.vi"
)
FILTER_MPA_VI = SAMPLES_ROOT.joinpath(
    "LabVIEW-OOP-Classes/DAQ/Analog Input/AI_class/"
    "utils/Filter - Moving Point Average.vi"
)
RUN_SERVICE_VI = SAMPLES_ROOT.joinpath(
    "measurement-plugin-labview/Source/Runtime/"
    "Measurements/Run Service.vi"
)


def _skip_if_missing(path: Path) -> None:
    if not path.exists():
        pytest.skip(f"Sample not available: {path}")


def _load(path: Path) -> tuple[InMemoryVIGraph, str]:
    g = InMemoryVIGraph()
    g.load_vi(str(path), mode=LoadMode.NONE)
    vi_name = vi_key(g, path.name)
    return g, vi_name


def _find_op(
    graph: InMemoryVIGraph, vi_name: str, nodes: list[AnyGraphNode], uid: str
) -> AnyGraphNode | None:
    """Recursively find a graph node by its trailing node uid (matches
    ``op.id``'s ``"<vi>::<uid>"`` suffix), searching every child (frame
    bodies and loop/IPES bodies alike -- ``child_nodes`` reaches both) --
    same shape as describe.py::_find_node, re-derived here to keep this test
    file self-contained."""
    for op in nodes:
        if op.id == uid or op.id.endswith(f"::{uid}"):
            return op
        found = _find_op(graph, vi_name, graph.child_nodes(op.id, vi_name), uid)
        if found is not None:
            return found
    return None


def _loop_op(path: Path, uid: str) -> LoopNode:
    g, vi_name = _load(path)
    op = _find_op(g, vi_name, g.top_level_nodes(vi_name), uid)
    assert isinstance(op, LoopNode), f"expected a LoopNode, got {op!r}"
    return op


def _tunnel_by_outer(op: LoopNode, outer_uid_suffix: str) -> Tunnel:
    tunnels = InMemoryVIGraph._tunnels_from_terminals(op.terminals)
    matches = [
        t for t in tunnels if t.outer_terminal_uid.endswith(f"::{outer_uid_suffix}")
    ]
    assert len(matches) == 1, (
        f"expected exactly one tunnel with outer uid {outer_uid_suffix},"
        f" got {[t.outer_terminal_uid for t in matches]}"
    )
    return matches[0]


# ---------------------------------------------------------------------------
# (1) Tunnel aggregation mode
# ---------------------------------------------------------------------------


class TestTunnelMode:
    @pytest.mark.needs_samples
    def test_indexing(self) -> None:
        """build.vi forLoop 287, lpTun dco uid 1457 (outer terminal uid
        1460, inner 1459) -- INDEXING: outer array[1] String, inner
        String."""
        _skip_if_missing(BUILD_VI)
        op = _loop_op(BUILD_VI, "287")
        tunnel = _tunnel_by_outer(op, "1460")
        assert tunnel.tunnel_type == "lpTun"
        assert tunnel.mode == TunnelMode.INDEXING

    @pytest.mark.needs_samples
    def test_input_no_indexing_is_passthrough(self) -> None:
        """run_diff.vi forLoop 1694 -- its lpTun tunnel (dco uid 1866, outer
        terminal uid 1896) is an INPUT tunnel with indexing OFF: outer==inner
        Path, whole value passes straight in. Input tunnels are only
        auto-index or no-indexing, so this is PASSTHROUGH -- NOT LAST_VALUE
        (a last-value is an output-only mode; the graph re-labels the parser's
        indexing-off default by direction, see construction.py)."""
        _skip_if_missing(RUN_DIFF_VI)
        op = _loop_op(RUN_DIFF_VI, "1694")
        tunnel = _tunnel_by_outer(op, "1896")
        assert tunnel.tunnel_type == "lpTun"
        assert tunnel.mode == TunnelMode.PASSTHROUGH
        assert tunnel.conditional is False

    @pytest.mark.needs_samples
    def test_concatenating(self) -> None:
        """DCAF-DAQModule 'Create Test Configuration.vi' forLoop 1094 --
        MEDIUM confidence (rare in corpus): a bare-dcoFiller-less lpTun with
        <TunnelType>02</TunnelType> (dco uid 5548, outer terminal uid 5565)."""
        _skip_if_missing(CREATE_TEST_CONFIG_VI)
        op = _loop_op(CREATE_TEST_CONFIG_VI, "1094")
        tunnel = _tunnel_by_outer(op, "5565")
        assert tunnel.tunnel_type == "lpTun"
        assert tunnel.mode == TunnelMode.CONCATENATING

    @pytest.mark.needs_samples
    def test_conditional(self) -> None:
        """DCAF-DAQModule testing/Config.vi forLoop 167 -- two lpTun tunnels
        (dco uid 180 and 186, outer terminal uids 179 and 185) carry
        <IsConditional>True</IsConditional> + a sibling <LpTunConditionDCO>.
        Conditional is an ORTHOGONAL modifier, not a mode: the base mode stays
        INDEXING (element into array), with conditional=True layered on
        (conditionally index each iteration's element)."""
        _skip_if_missing(CONFIG_VI)
        op = _loop_op(CONFIG_VI, "167")
        loop_terms = {t.id for t in op.terminals}
        for outer_uid in ("179", "185"):
            tunnel = _tunnel_by_outer(op, outer_uid)
            assert tunnel.tunnel_type == "lpTun"
            assert tunnel.mode == TunnelMode.INDEXING
            assert tunnel.conditional is True
            # Linked to its own condition terminal, a Boolean input on the loop.
            assert tunnel.condition_terminal_uid in loop_terms

    @pytest.mark.needs_samples
    def test_conditional_output_without_indexing_is_last_value(self) -> None:
        """Force Icon Editor to Unload.vi forLoop 848 -- lpTun dco 1876 (outer
        terminal 1882) is a Conditional OUTPUT tunnel with no indexing record
        (no ``innerLpTunDCO``), so the parser alone reads PASSTHROUGH; its
        outer side is the same String as the inner, so it is a last-value
        tunnel. Its ``<LpTunConditionDCO uid="1938">`` is a border dco whose
        termList is [1940, 1941]: 1940, wired from the Not node inside the
        loop, is the condition terminal."""
        _skip_if_missing(FORCE_UNLOAD_VI)
        op = _loop_op(FORCE_UNLOAD_VI, "848")
        tunnel = _tunnel_by_outer(op, "1882")
        assert tunnel.mode == TunnelMode.LAST_VALUE
        assert tunnel.conditional is True
        assert tunnel.condition_terminal_uid is not None
        assert tunnel.condition_terminal_uid.endswith("::1940")

    @pytest.mark.needs_samples
    def test_get_context_json_shows_condition(self) -> None:
        """The loop's output tunnel entry names the net wired to its
        condition terminal."""
        _skip_if_missing(FORCE_UNLOAD_VI)
        g, vi_name = _load(FORCE_UNLOAD_VI)
        d = netlist_to_dict(build_netlist_from_graph(g, vi_name))
        scope = _find_scope(d["body"], "848")
        assert scope is not None
        conditional = [t for t in scope["terminals"] if t["conditional"]]
        assert len(conditional) == 1
        assert conditional[0]["direction"] == "out"
        assert conditional[0]["mode"] == "LAST_VALUE"
        (drive,) = [o for o in scope["outputs"] if o["net"] == conditional[0]["net"]]
        assert drive["kind"] == "loop-output-tunnel"
        assert drive["condition"]["node"] == "2009"
        assert drive["condition"]["terminal"] == ".not. x?"

    @pytest.mark.needs_samples
    def test_describe_text_lists_the_loop_tunnels(self) -> None:
        """Plain-text describe lists a loop's tunnels in LabVIEW's words, each
        with what it carries and a Conditional one's condition -- on Config.vi
        a Boolean constant wired to both condition terminals."""
        _skip_if_missing(CONFIG_VI)
        g, vi_name = _load(CONFIG_VI)
        text = describe_vi(g, vi_name)
        assert (
            "  Tunnels:\n"
            "    in  count terminal\n"
            "    in  indexing tunnel (DevNames)\n"
            "    out conditional indexing tunnel (Real Device Product Types),"
            " condition ← True\n"
            "    out conditional indexing tunnel (BusType), condition ← True"
        ) in text

    @pytest.mark.needs_samples
    def test_get_context_json_shows_tunnel_mode(self) -> None:
        """netlist_to_dict (the MCP get_context tool's JSON shape) carries
        the tunnel mode through as a lower-case token."""
        _skip_if_missing(BUILD_VI)
        g, vi_name = _load(BUILD_VI)
        d = netlist_to_dict(build_netlist_from_graph(g, vi_name))
        scope = _find_scope(d["body"], "287")
        assert scope is not None
        assert "INDEXING" in {t["mode"] for t in scope["terminals"]}


def test_conditional_tunnel_links_its_condition_terminal() -> None:
    """A Conditional lpTun names its condition dco in ``<LpTunConditionDCO>``;
    that dco is another border term of the same loop with termList
    [inner, outer] -- the inner face is the condition terminal. Same shape as
    every conditional tunnel in the sample corpus (77 of 77)."""
    root = ET.fromstring(
        """
        <root>
          <SL__arrayElement class="forLoop" uid="10">
            <termList elements="2">
              <SL__arrayElement class="term" uid="12">
                <dco class="lpTun" uid="11">
                  <termList elements="2">
                    <SL__arrayElement uid="13" />
                    <SL__arrayElement uid="12" />
                    </termList>
                  <IsConditional>True</IsConditional>
                  <LpTunConditionDCO uid="20" />
                  </dco>
                </SL__arrayElement>
              <SL__arrayElement class="term" uid="22">
                <dco class="lpTunConditionDCO" uid="20">
                  <termList elements="2">
                    <SL__arrayElement uid="21" />
                    <SL__arrayElement uid="22" />
                    </termList>
                  <lpTunDCO uid="11" />
                  </dco>
                </SL__arrayElement>
              </termList>
            </SL__arrayElement>
        </root>
        """
    )
    (loop,) = extract_loops(root)
    (tunnel,) = loop.tunnels
    assert tunnel.conditional is True
    assert tunnel.condition_terminal_uid == "21"


class TestLpTunModeSynthetic:
    """PASSTHROUGH has no maintainer-cited corpus example -- exercise
    ``extract_tunnel_mapping`` directly against a hand-built ``dco`` element
    matching the corpus shape found while implementing this feature (a bare
    ``<dcoFiller>``, no ``<innerLpTunDCO>``, no ``<TunnelType>``)."""

    def test_passthrough(self) -> None:
        dco = ET.fromstring(
            """
            <dco class="lpTun" uid="1">
              <objFlags>2048</objFlags>
              <termList elements="2">
                <SL__arrayElement uid="2" />
                <SL__arrayElement uid="3" />
                </termList>
              <typeDesc>TypeID(1)</typeDesc>
              <dcoFiller>512</dcoFiller>
              <termBounds>(0, 0, 9, 9)</termBounds>
              </dco>
            """
        )
        tunnels = extract_tunnel_mapping(dco, "lpTun")
        assert len(tunnels) == 1
        assert tunnels[0].mode == TunnelMode.PASSTHROUGH

    @staticmethod
    def _lp_tun(
        inner_objflags: str | None,
        *,
        tunnel_type: str | None = None,
        conditional: bool = False,
    ) -> ET.Element:
        """A lpTun dco with an innerLpTunDCO carrying the given objFlags (the
        auto-index flag lives in bit 0x400000 there). Optional <TunnelType>
        (older explicit index encoding) and <IsConditional>."""
        of = (
            f"<objFlags>{inner_objflags}</objFlags>"
            if inner_objflags is not None
            else ""
        )
        tt = f"<TunnelType>{tunnel_type}</TunnelType>" if tunnel_type else ""
        cond = "<IsConditional>True</IsConditional>" if conditional else ""
        return ET.fromstring(
            f"""
            <dco class="lpTun" uid="1">
              <objFlags>2049</objFlags>
              <termList elements="2">
                <SL__arrayElement uid="2" />
                <SL__arrayElement uid="3" />
                </termList>
              <typeDesc>TypeID(1)</typeDesc>
              {tt}{cond}
              <innerLpTunDCO class="innerLpTun" uid="4">
                {of}
                <termList elements="2">
                  <SL__arrayElement uid="2" />
                  <SL__arrayElement uid="3" />
                  </termList>
                <typeDesc>TypeID(2)</typeDesc>
                <lpTunDCO uid="1" />
                </innerLpTunDCO>
              </dco>
            """
        )

    def test_indexing_from_flag_bit(self) -> None:
        """The auto-index flag is innerLpTunDCO objFlags bit 0x400000 -- set,
        with NO <TunnelType>, still decodes to INDEXING (the 153-tunnel case
        the old <TunnelType>-only rule missed)."""
        t = extract_tunnel_mapping(self._lp_tun("4194304"), "lpTun")[0]
        assert t.mode == TunnelMode.INDEXING
        assert t.conditional is False

    def test_indexing_from_tunnel_type(self) -> None:
        """The older explicit encoding (<TunnelType>, flag bit clear) also
        decodes to INDEXING."""
        t = extract_tunnel_mapping(self._lp_tun("16777216", tunnel_type="01"), "lpTun")[
            0
        ]
        assert t.mode == TunnelMode.INDEXING

    def test_last_value_flag_clear(self) -> None:
        """innerLpTunDCO present, index bit clear, no <TunnelType> -> the base
        mode is LAST_VALUE (an output tunnel passing the final value; the graph
        re-labels an input tunnel here as PASSTHROUGH by direction)."""
        t = extract_tunnel_mapping(self._lp_tun("0"), "lpTun")[0]
        assert t.mode == TunnelMode.LAST_VALUE
        assert t.conditional is False

    def test_conditional_is_orthogonal_to_base_mode(self) -> None:
        """<IsConditional>True with the index flag set -> base INDEXING +
        conditional=True (the modifier layers on, never replaces the mode)."""
        t = extract_tunnel_mapping(self._lp_tun("4194304", conditional=True), "lpTun")[
            0
        ]
        assert t.mode == TunnelMode.INDEXING
        assert t.conditional is True

    def test_non_lp_tun_never_gets_a_mode(self) -> None:
        """mode is an lpTun-only concept -- lSR/rSR/lMax/... always None,
        even though they share the same extract_tunnel_mapping codepath."""
        dco = ET.fromstring(
            """
            <dco class="lMax" uid="1">
              <termList elements="2">
                <SL__arrayElement uid="2" />
                <SL__arrayElement uid="3" />
                </termList>
              <dcoFiller>512</dcoFiller>
              </dco>
            """
        )
        tunnels = extract_tunnel_mapping(dco, "lMax")
        assert len(tunnels) == 1
        assert tunnels[0].mode is None


# ---------------------------------------------------------------------------
# (2) Shift register init / stacked
# ---------------------------------------------------------------------------


class TestShiftRegister:
    @pytest.mark.needs_samples
    def test_lsr_initialized(self) -> None:
        """build.vi forLoop 287, lSR uid 1513 -- its outer terminal is wired
        from outside the loop (a signal in the enclosing diagram's
        signalList) -- initialized."""
        _skip_if_missing(BUILD_VI)
        op = _loop_op(BUILD_VI, "287")
        tunnel = _tunnel_by_outer(op, "1513")
        assert tunnel.tunnel_type == "lSR"
        assert tunnel.sr_initialized is True

    @pytest.mark.needs_samples
    def test_rsr_normal_stack_depth(self) -> None:
        """build.vi forLoop 287's rSR (uid 269, outer terminal uid 1510) is a
        normal, unstacked shift register -- lsrDCOList has exactly 1 entry."""
        _skip_if_missing(BUILD_VI)
        op = _loop_op(BUILD_VI, "287")
        tunnel = _tunnel_by_outer(op, "1510")
        assert tunnel.tunnel_type == "rSR"
        assert tunnel.sr_stack_depth == 1

    @pytest.mark.needs_samples
    def test_stacked_shift_register_20_deep(self) -> None:
        """LabVIEW-OOP-Classes 'Filter - Moving Point Average.vi' -- rSR uid
        536 (outer terminal uid 550) lists 20 lSR uids in its lsrDCOList."""
        _skip_if_missing(FILTER_MPA_VI)
        g, vi_name = _load(FILTER_MPA_VI)
        loops: list[LoopNode] = []
        _collect_loops(g, vi_name, g.top_level_nodes(vi_name), loops)
        rsr_tunnels = [
            t
            for lo in loops
            for t in _loop_tunnels(lo)
            if t.tunnel_type == "rSR" and t.outer_terminal_uid.endswith("::550")
        ]
        assert len(rsr_tunnels) == 1
        assert rsr_tunnels[0].sr_stack_depth == 20

    @pytest.mark.needs_samples
    def test_stacked_shift_register_uninitialized_lsrs(self) -> None:
        """Same VI/loop: every lSR in the 20-deep stack is uninitialized --
        none of their outer terminals carry an external wire (spot-checked
        against uid 553, the first lSR in the stack)."""
        _skip_if_missing(FILTER_MPA_VI)
        g, vi_name = _load(FILTER_MPA_VI)
        loops: list[LoopNode] = []
        _collect_loops(g, vi_name, g.top_level_nodes(vi_name), loops)
        lsr_tunnels = [
            t
            for lo in loops
            for t in _loop_tunnels(lo)
            if t.tunnel_type == "lSR" and t.outer_terminal_uid.endswith("::553")
        ]
        assert len(lsr_tunnels) == 1
        assert lsr_tunnels[0].sr_initialized is False
        # Every lSR feeding this rSR's stack is uninitialized (not just the
        # one spot-checked above).
        all_lsr = [
            t for lo in loops for t in _loop_tunnels(lo) if t.tunnel_type == "lSR"
        ]
        assert len(all_lsr) == 20
        assert all(t.sr_initialized is False for t in all_lsr)

    @pytest.mark.needs_samples
    def test_get_context_json_shows_sr_facts(self) -> None:
        _skip_if_missing(FILTER_MPA_VI)
        g, vi_name = _load(FILTER_MPA_VI)
        d = netlist_to_dict(build_netlist_from_graph(g, vi_name))
        registers = [
            t
            for scope in _iter_scopes(d["body"])
            for t in scope.get("terminals", [])
            if t["net"]["kind"] == "shift register"
        ]
        assert any(t["depth"] == 20 for t in registers)
        stacked = next(t for t in registers if t["depth"] == 20)
        assert len(stacked["back"]) == 19


def _collect_loops(
    graph: InMemoryVIGraph,
    vi_name: str,
    nodes: list[AnyGraphNode],
    acc: list[LoopNode],
) -> None:
    for op in nodes:
        if isinstance(op, LoopNode):
            acc.append(op)
        _collect_loops(graph, vi_name, graph.child_nodes(op.id, vi_name), acc)


def _loop_tunnels(loop: LoopNode) -> list[Tunnel]:
    return InMemoryVIGraph._tunnels_from_terminals(loop.terminals)


# ---------------------------------------------------------------------------
# (3) For-loop parallelism
# ---------------------------------------------------------------------------


class TestForLoopParallelism:
    @pytest.mark.needs_samples
    def test_parallel_with_static_workers(self) -> None:
        """measurement-plugin-labview 'Run Service.vi' forLoop 2090 --
        <ParForWorkers> present + <ParForNumStaticWorkers>08</...> -> 8."""
        _skip_if_missing(RUN_SERVICE_VI)
        op = _loop_op(RUN_SERVICE_VI, "2090")
        assert op.parallel is True
        assert op.parallel_static_workers == 8

    @pytest.mark.needs_samples
    def test_non_parallel_for_loop(self) -> None:
        """A for-loop with no <ParForWorkers> child (the overwhelming common
        case -- build.vi forLoop 287 is a plain serial for-loop) parses
        parallel=False / parallel_static_workers=None, never a guessed
        default like 1 worker."""
        _skip_if_missing(BUILD_VI)
        op = _loop_op(BUILD_VI, "287")
        assert op.parallel is False
        assert op.parallel_static_workers is None

    @pytest.mark.needs_samples
    def test_get_context_json_shows_parallel(self) -> None:
        _skip_if_missing(RUN_SERVICE_VI)
        g, vi_name = _load(RUN_SERVICE_VI)
        d = netlist_to_dict(build_netlist_from_graph(g, vi_name))
        scope = _find_scope(d["body"], "2090")
        assert scope is not None
        assert scope["settings"] == {
            "kind": "for",
            "parallel": True,
            "parallel-instances": 8,
        }


# ---------------------------------------------------------------------------
# netlist_to_dict JSON-tree search helpers
# ---------------------------------------------------------------------------


def _iter_scopes(items: list[dict]) -> list[dict]:
    """Every scope dict anywhere in a netlist body tree, recursively."""
    found: list[dict] = []
    for item in items:
        if "frames" not in item:
            continue
        found.append(item)
        for frame in item["frames"]:
            found.extend(_iter_scopes(frame["body"]))
    return found


def _find_scope(items: list[dict], uid: str) -> dict | None:
    for scope in _iter_scopes(items):
        if scope["uid"] == uid:
            return scope
    return None


@pytest.mark.parametrize(
    ("vi_path", "loop_uid", "expected"),
    [
        (FORCE_UNLOAD_VI, "848", {"1882": "1940"}),
        (CONFIG_VI, "167", {"179": "194", "185": "198"}),
    ],
)
@pytest.mark.needs_samples
def test_render_draws_each_condition_terminal_under_its_tunnel(
    vi_path: Path, loop_uid: str, expected: dict[str, str]
) -> None:
    """A Conditional tunnel's condition terminal is drawn (as a ``?`` glyph)
    at its own saved bounds, directly under its tunnel and touching it -- the
    same spot LabVIEW draws it."""
    _skip_if_missing(vi_path)
    g = InMemoryVIGraph()
    g.load_vi(str(vi_path), mode=LoadMode.NONE, layout=True)
    vi_name = vi_key(g, vi_path.name)
    layout = g.get_layout(vi_name)
    assert layout is not None
    op = _find_op(g, vi_name, g.top_level_nodes(vi_name), loop_uid)
    assert isinstance(op, LoopNode)
    borders = {
        b.terminal.id.rsplit("::", 1)[-1]: b
        for b in _structure_borders(op, layout, vi_name)
        if b.terminal is not None
    }
    conditions = {
        uid for uid, b in borders.items() if b.glyph_kind == "tunnel_condition"
    }
    assert conditions == set(expected.values())
    for tunnel_uid, condition_uid in expected.items():
        tx1, _, tx2, ty2 = layout.node_bounds[tunnel_uid]
        cx1, cy1, cx2, _ = borders[condition_uid].bounds
        assert (cx1, cx2, cy1) == (tx1, tx2, ty2)  # same column, just below
        # The drawn outlines fill those bounds, so the two boxes touch.
        _, _, _, drawn_ty2 = _drawn_box(borders[tunnel_uid])
        drawn_cx1, drawn_cy1, drawn_cx2, _ = _drawn_box(borders[condition_uid])
        assert drawn_cy1 == pytest.approx(drawn_ty2, abs=0.1)
        assert (drawn_cx1, drawn_cx2) == pytest.approx((tx1, tx2), abs=0.1)


def _drawn_box(border: RenderBorderTerminal) -> tuple[float, float, float, float]:
    """Outer edges of the first box a border glyph draws, stroke included."""
    backend = SvgBackend()
    _draw_border_terminal(border, backend, DEFAULT_THEME)
    svg = backend.render(border.bounds)
    rect = re.search(
        r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"'
        r'[^>]*stroke-width="([\d.]+)"',
        svg,
    )
    assert rect is not None
    x, y, w, h, stroke = (float(v) for v in rect.groups())
    half = stroke / 2
    return x - half, y - half, x + w + half, y + h + half
