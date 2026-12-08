"""Tests for task #19 — VI properties + health surfaced in the render
viewer, SVG-embedded (a single-glyph toolbar button + collapsible popover; no
header chips — the popover is the sole properties surface) — plus its
diff-viewer counterpart (a vi-node-properties follow-up):

  - the SAME shared popover (grouped VALUES: Version/Execution/Window/
    Toolbar/Instance/Kind/Health), sourced from the AFTER pane's dataset,
    with rows that differ from the BEFORE pane highlighted amber;
  - the SAME properties button, ringed amber when >=1 shown value changed;
  - VI-Properties changes as first-class entries in the diff's CHANGES list
    (Flat AND Tree), counted in the header's "modified" tally. VIHealth is
    NOT diffed (see graph/diff.py's diff-philosophy note) -- the popover
    still shows/highlights it from each pane's raw data-lv-health facet, but
    a health flip never appears in the CHANGES list or the "modified" tally.

Mirrors ``tests/test_render_viewer.py``'s patterns: a pure-unit test with a
stub SVG (no sample VI needed) proving the button/panel markup + JS get wired
into ``build_render_viewer``'s output, plus an end-to-end test over the
JKI-VI-Tester corpus's ``VITester_Item_Init.vi`` (password-protected +
reentrant — the exact "notable properties" sample task #19 calls for) proving
the root ``<svg>`` actually carries the expected ``data-lv-properties``/
``data-lv-health`` JSON.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lvkit.graph.core import InMemoryVIGraph
from lvkit.graph.diff import ChangeMap, ElementChange, diff_uid
from lvkit.graph.loading import LoadMode
from lvkit.graph.models import (
    ExecutionProps,
    KindProps,
    LockState,
    Priority,
    Reentrancy,
    TypedefStatus,
    VIHealth,
    VIProperties,
)
from lvkit.render import render_vi
from lvkit.render.diff_viewer import build_diff_viewer
from lvkit.render.properties_panel import PROPERTIES_GLYPH
from lvkit.render.render_viewer import build_render_viewer
from tests.helpers import vi_key
from tests.samples import SAMPLES_ROOT

# The content-rich VI the vi-node-properties diff sample uses (a real class
# method, NOT the gutted VITester built project) — same VI loaded twice with
# flipped property/health facets, mirroring outputs/diff_properties_sample.
_RUN_VI = SAMPLES_ROOT.joinpath("JKI-VI-Tester/source/Classes/TestCase/run.vi")


def _require_run_vi() -> Path:
    if not _RUN_VI.exists():
        pytest.skip("JKI-VI-Tester sample corpus not available")
    return _RUN_VI


def _load_run_vi() -> tuple[InMemoryVIGraph, str]:
    graph = InMemoryVIGraph()
    graph.load_vi(str(_RUN_VI), mode=LoadMode.NONE, layout=True)
    return graph, vi_key(graph, _RUN_VI.name)


def _flipped_run_vi_graphs() -> tuple[
    InMemoryVIGraph,
    str,
    InMemoryVIGraph,
    str,
]:
    """Two loads of ``run.vi``, facets reset to clean defaults then the AFTER
    side flipped to notable values — the exact scenario
    ``outputs/diff_properties_sample.html`` builds from."""
    graph_a, vi_a = _load_run_vi()
    graph_b, vi_b = _load_run_vi()
    graph_a._vi_properties[vi_a] = VIProperties()
    graph_a._vi_health[vi_a] = VIHealth()
    graph_b._vi_properties[vi_b] = VIProperties(
        lock_state=LockState.PASSWORD_PROTECTED,
        execution=ExecutionProps(
            reentrancy=Reentrancy.SHARED_CLONE,
            priority=Priority.SUBROUTINE,
        ),
        kind=KindProps(typedef_status=TypedefStatus.TYPEDEF),
    )
    graph_b._vi_health[vi_b] = VIHealth(bad_node=True)
    return graph_a, vi_a, graph_b, vi_b


# Both copies in the JKI-VI-Tester sample corpus are password-protected +
# reentrant (same VI, project-linked twice) — pick whichever is present.
_VITESTER_ITEM_INIT_CANDIDATES = [
    SAMPLES_ROOT.joinpath(
        "JKI-VI-Tester/source/Built Project Integration"
        "/VITester_Item_Init.vi"
    ),
    SAMPLES_ROOT.joinpath(
        "JKI-VI-Tester/source/LabVIEW Project Plugin"
        "/VITester_Item_Init.vi"
    ),
]


def _find_vitester_item_init() -> Path | None:
    for p in _VITESTER_ITEM_INIT_CANDIDATES:
        if p.exists():
            return p
    return None


def _require_vitester_item_init() -> Path:
    vi = _find_vitester_item_init()
    if vi is None:
        pytest.skip("JKI-VI-Tester sample corpus not available")
    return vi


def _load(vi_path: Path) -> tuple[InMemoryVIGraph, str]:
    graph = InMemoryVIGraph()
    graph.load_vi(str(vi_path), mode=LoadMode.NONE, layout=True)
    return graph, vi_key(graph, vi_path.name)


class TestSvgCarriesPropertiesData:
    """Part A: the root <svg> is the single carrier for VIProperties/
    VIHealth — both the viewer chrome AND a host that only sees the raw
    SVG (e.g. the VS Code extension) read from it."""

    @pytest.mark.needs_samples
    def test_password_protected_reentrant_vi_embeds_expected_json(self):
        vi_path = _require_vitester_item_init()
        graph, vi = _load(vi_path)
        svg = render_vi(graph, vi)
        assert svg is not None

        assert "data-lv-properties=" in svg
        assert "data-lv-health=" in svg

        # Pull the JSON back out of the attribute and parse it for real,
        # rather than substring-matching — proves it's valid, well-formed
        # JSON, not just a string that happens to contain the right text.
        props_json = _extract_attr(svg, "data-lv-properties")
        health_json = _extract_attr(svg, "data-lv-health")
        props = json.loads(props_json)
        health = json.loads(health_json)

        assert props["lock_state"] == "password_protected"
        assert props["execution"]["reentrancy"] == "preallocated_clone"
        assert props["kind"]["typedef_status"] == "not_a_typedef"
        assert health["is_broken"] is False

    @pytest.mark.needs_samples
    def test_unloaded_vi_gets_all_default_properties_never_raises(self):
        """A VI the graph doesn't know about (or hasn't parsed the LVSR block
        for) degrades to the all-defaults VIContext — render must never raise
        just because properties/health are unavailable."""
        vi_path = _require_vitester_item_init()
        graph, vi = _load(vi_path)
        svg = render_vi(graph, vi)
        assert svg is not None
        # Sanity: still valid JSON even for the common (mostly-default) case.
        json.loads(_extract_attr(svg, "data-lv-properties"))
        json.loads(_extract_attr(svg, "data-lv-health"))


def _extract_attr(svg: str, attr: str) -> str:
    """Pull a single-quoted ``attr='...'`` value out of the root <svg> tag."""
    head = svg.split(">", 1)[0]
    marker = f"{attr}='"
    start = head.index(marker) + len(marker)
    end = head.index("'", start)
    return head[start:end]


class TestBuildRenderViewerPropertiesChrome:
    """Part B: the single-glyph button + collapsible popover are wired into
    build_render_viewer's output — pure unit test, no sample VI needed (stub
    SVG mirrors test_render_viewer.py's TestBuildRenderViewerPureUnit). No
    header chips: the popover is the SOLE properties surface (design change —
    header space is tight, and the popover is one click away)."""

    def _html(self) -> str:
        svg = (
            "<svg id='lv-stub' data-lv-properties='{\"lock_state\":"
            '"password_protected"}\' data-lv-health=\'{"is_broken":'
            "false}'>DIAGRAM-MARKER</svg>"
        )
        return build_render_viewer(svg, title="Stub VI")

    def test_toggle_button_and_panel_present(self):
        html = self._html()
        assert 'id="lvkitPropsBtn"' in html
        assert 'id="lvkitPropsPanel"' in html
        # Plain unicode glyph, shared toolbar-button styling — no drawn SVG
        # icon, no chip container (dropped: the popover is the sole
        # properties surface).
        assert 'id="lvkitPropsBtn" type="button" class="lvkit-theme-btn"' in html
        assert f">{PROPERTIES_GLYPH}</button>" in html
        assert "<svg" not in html.split("lvkitPropsBtn")[1].split("</button>")[0]
        assert 'id="lvkitChips"' not in html

    def test_button_lives_in_titlerow_not_controls(self):
        """The button sits on the title row (right-justified next to the VI
        name), NOT in the zoom/theme .controls group."""
        html = self._html()
        title_start = html.index('<div class="titlerow">')
        title_row = html[title_start : html.index("</div>", title_start)]
        assert 'id="lvkitPropsBtn"' in title_row
        assert "Stub VI" in title_row  # __TITLE__ landed in the SAME row
        controls_start = html.index('<div class="controls">')
        controls = html[controls_start : html.index("</div>", controls_start)]
        assert 'id="lvkitPropsBtn"' not in controls

    def test_script_reads_dataset_not_re_deriving_state(self):
        """The panel script must read straight off the embedded SVG's
        dataset (the single source of truth) — never recompute state some
        other way."""
        html = self._html()
        # Read via the shared lvkitReadData(el, key) helper, which pulls
        # el.dataset[key] -- still straight off the embedded SVG's dataset.
        assert "el.dataset[key]" in html
        assert "lvkitReadData(svg, 'lvProperties')" in html
        assert "lvkitReadData(svg, 'lvHealth')" in html
        # The panel groups these fields straight from the dataset (no
        # separate hand-typed chip-condition list anymore).
        assert "lock_state" in html
        assert "is_broken" in html

    def test_panel_collapsed_by_default(self):
        html = self._html()
        assert '<div class="lvkit-props-panel" id="lvkitPropsPanel" hidden>' in html

    def test_no_before_side_so_no_change_highlight_class_ever_applied(self):
        """The single-VI panel shares _PANEL_BODY_JS with the diff panel, but
        never supplies a "before" dataset -- so `changed` is always false and
        `.lvkit-prop-changed` never gets applied. The button also never wears
        the diff-only ring class."""
        html = self._html()
        assert "beforeProps = null" in html
        assert "lvkit-props-changed" not in html

    def test_panel_is_diagram_surface_not_window_chrome(self):
        """DESIGN LAW (revised): the properties popover is part of the VI VIEW
        SPACE — pinned WITHIN the diagram stage (position:absolute, moved into
        .stage-wrap) and themed to the DIAGRAM via the --d* tokens (which follow
        the data-theme toggle in the template). It must NOT paint itself with the
        window-chrome tokens (--panel/--fg-muted) nor pin to the window."""
        html = self._html()
        assert ".lvkit-props-panel{" in html
        start = html.index(".lvkit-props-panel{")
        end = html.index("</style>", start)
        panel_css = html[start:end]
        # Themed by the diagram-surface tokens…
        assert "var(--dpanel)" in panel_css and "var(--dfg-muted)" in panel_css
        # …never the window-chrome palette.
        assert "var(--panel)" not in panel_css and "var(--fg-muted)" not in panel_css
        # Pinned WITHIN the diagram view, not fixed to the window.
        assert "position:absolute" in panel_css and "position:fixed" not in panel_css

    def test_every_placeholder_substituted(self):
        html = self._html()
        for marker in ("__PROPERTIES_BTN__", "__PROPERTIES_PANEL__"):
            assert marker not in html


class TestBuildRenderViewerPropertiesEndToEnd:
    @pytest.mark.needs_samples
    def test_real_password_protected_vi_html_carries_data_attrs(self):
        vi_path = _require_vitester_item_init()
        graph, vi = _load(vi_path)
        svg = render_vi(graph, vi, theme_mode="auto")
        assert svg is not None

        html = build_render_viewer(svg, title=vi)
        assert "password_protected" in html
        assert 'id="lvkitPropsBtn"' in html
        assert 'id="lvkitChips"' not in html


class TestBuildDiffViewerPropertiesChrome:
    """The diff viewer's properties button + popover: pure-unit tests with
    stub before/after SVGs (mirrors TestBuildRenderViewerPropertiesChrome
    above), proving the button, the shared value-popover, and the
    dual-dataset JS get wired into build_diff_viewer's output."""

    def _html(
        self,
        before_props: str = '{"lock_state":"unlocked"}',
        after_props: str = '{"lock_state":"password_protected"}',
    ) -> str:
        before_svg = (
            f"<svg id='lv-before' data-lv-properties='{before_props}' "
            "data-lv-health='{}'>BEFORE-MARKER</svg>"
        )
        after_svg = (
            f"<svg id='lv-after' data-lv-properties='{after_props}' "
            "data-lv-health='{}'>AFTER-MARKER</svg>"
        )
        cmap = ChangeMap(changes=[], common_node_uids=[])
        return build_diff_viewer(
            cmap,
            before_svg,
            after_svg,
            title="Stub diff",
            before_label="before",
            after_label="after",
        )

    def test_properties_button_present(self):
        html = self._html()
        assert 'id="lvkitDiffPropsBtn"' in html
        assert f">{PROPERTIES_GLYPH}</button>" in html
        assert 'id="lvkitDiffPropsPanel"' in html
        # No chips in the diff viewer either.
        assert "lvkit-chip" not in html

    def test_button_lives_in_titles_row_not_controls(self):
        """The button sits right-justified on the title row (the VI name(s)
        row), NOT the zoom/hl/theme .controls.right cluster."""
        html = self._html()
        start = html.index('<div class="titles">')
        end = html.index("</div>", start)
        titles_row = html[start:end]
        assert 'id="lvkitDiffPropsBtn"' in titles_row
        assert "Stub diff" in titles_row  # __TITLE__ landed in the SAME row
        # Exactly one occurrence, and it sits BEFORE both the mode-toggle
        # controls group and the zoom/hl/theme .controls.right cluster --
        # i.e. inside .titles, not relocated-but-duplicated.
        assert html.count('id="lvkitDiffPropsBtn"') == 1
        btn_i = html.index('id="lvkitDiffPropsBtn"')
        assert btn_i < html.index('<div class="controls grow">')
        assert btn_i < html.index('class="controls right"')

    def test_shared_popover_not_a_bespoke_changes_list(self):
        """The diff panel reuses the SAME grouped-VALUE rendering as the
        single-VI panel (Version/Execution/Window/Toolbar/Instance/Kind/
        Health groups via the shared _PANEL_BODY_JS) -- not a separate
        changes-only list. Both panels must therefore share the SAME group
        titles/markup vocabulary in their emitted script."""
        single_html = build_render_viewer(
            "<svg id='lv-stub' data-lv-properties='{}' data-lv-health='{}'>M</svg>",
            title="Stub VI",
        )
        diff_html = self._html()
        markers = ('"Version"', '"Execution"', '"Health"', "function group(")
        for marker in markers:
            assert marker in single_html
            assert marker in diff_html

    def test_script_reads_both_panes_datasets(self):
        html = self._html()
        assert "beforePane" in html and "afterPane" in html
        # AFTER supplies the shown values ("props"/"health", like the
        # single-VI panel); BEFORE supplies the comparison-only side
        # ("beforeProps"/"beforeHealth") used purely for highlighting. Both
        # sides read through the shared lvkitReadData(el, key) helper.
        assert "lvkitReadData(afterSvg, 'lvProperties')" in html
        assert "lvkitReadData(beforeSvg, 'lvProperties')" in html
        assert "lvkitReadData(afterSvg, 'lvHealth')" in html
        assert "lvkitReadData(beforeSvg, 'lvHealth')" in html
        assert "beforeProps" in html and "beforeHealth" in html
        # NOTE: the properties/health POPOVER panel (this section) always
        # shows the raw VIHealth facet regardless of whether health is
        # diffed -- it's independent of the diff's CHANGES list, which
        # never carries a health entry (see TestClickToRevealPropertyRow's
        # module docstring and test_diff_properties.py::TestHealthNeverDiffed).

    def test_ring_and_highlight_css_key_off_mod(self):
        """The ring/changed-row CSS keys off --mod (the SAME amber the
        "modified" legend swatch uses)."""
        html = self._html()
        assert "lvkit-props-changed" in html
        assert "lvkit-prop-changed" in html
        assert "var(--mod)" in html

    def test_every_placeholder_substituted(self):
        html = self._html()
        for marker in ("__DIFF_PROPERTIES_BTN__", "__DIFF_PROPERTIES_PANEL__"):
            assert marker not in html


class TestBuildDiffViewerPropertiesEndToEnd:
    """Real before/after graphs (same VI loaded twice, facets reset then
    flipped on the AFTER side) -- proves the two panes actually embed
    DIFFERING data-lv-properties/data-lv-health JSON, so the client-side
    diff the pure-unit tests above exercise statically has real changed data
    to compute over, AND that build_diff_viewer folds the metadata changes
    into the CHANGES list + "modified" tally."""

    @pytest.mark.needs_samples
    def test_before_after_panes_embed_differing_property_json(self):
        _require_run_vi()
        graph_a, vi_a, graph_b, vi_b = _flipped_run_vi_graphs()

        before_svg = render_vi(graph_a, vi_a, interactive=False, theme_mode="auto")
        after_svg = render_vi(graph_b, vi_b, interactive=False, theme_mode="auto")
        assert before_svg is not None and after_svg is not None
        assert "password_protected" not in before_svg
        assert "password_protected" in after_svg

        cmap = diff_uid(graph_a, graph_b, vi_a, vi_b)
        html = build_diff_viewer(
            cmap,
            before_svg,
            after_svg,
            title="run.vi",
            before_label="before",
            after_label="after",
        )
        assert 'id="lvkitDiffPropsBtn"' in html
        assert before_svg in html and after_svg in html

    @pytest.mark.needs_samples
    def test_metadata_changes_appear_in_changes_list_and_modified_tally(self):
        """Property changes are ordinary ``kind="property"`` ``ElementChange``
        entries INSIDE ``cmap`` now (computed by ``graph.diff.diff_uid``
        itself, see ``_mk_metadata_change``) -- ``build_diff_viewer`` just
        serializes ``cmap``, so they show up in ``__CHANGES__``/``__MOD__``
        for free, with no separate re-derivation from the two SVGs' embedded
        data-lv-* JSON. VI health (``is_broken``, flipped by
        ``_flipped_run_vi_graphs``) is deliberately NEVER diffed -- it must
        carry NO ``kind="health"`` entry and NO ``health:``-prefixed uid
        anywhere in the serialized output, even though the two panes'
        embedded ``data-lv-health`` JSON genuinely differs (the properties
        POPOVER, tested separately above, still reads that raw facet)."""
        _require_run_vi()
        graph_a, vi_a, graph_b, vi_b = _flipped_run_vi_graphs()

        before_svg = render_vi(graph_a, vi_a, interactive=False, theme_mode="auto")
        after_svg = render_vi(graph_b, vi_b, interactive=False, theme_mode="auto")
        assert before_svg is not None and after_svg is not None

        cmap = diff_uid(graph_a, graph_b, vi_a, vi_b)
        html = build_diff_viewer(
            cmap,
            before_svg,
            after_svg,
            title="run.vi",
            before_label="before",
            after_label="after",
        )

        # Four property changes: lock, priority, reentrancy, typedef_status
        # (all "property" -- kind is a VIProperties sub-struct) -- see
        # _flipped_run_vi_graphs. detail carries the raw unicode arrow (JSON
        # contract, same as every other kind) -- json.dumps escapes it to
        # → (ensure_ascii, the default).
        assert '"kind": "property"' in html
        assert '"kind": "health"' not in html
        assert '"uid": "property:lock_state"' in html
        assert '"label": "lock"' in html
        assert '"detail": "unlocked \\u2192 password_protected"' in html
        assert '"label": "reentrancy"' in html
        assert '"detail": "non_reentrant \\u2192 shared_clone"' in html
        assert '"label": "priority"' in html
        assert '"detail": "normal \\u2192 subroutine"' in html
        assert '"uid": "health:broken"' not in html
        assert '"change": "modified"' in html
        assert "modified 4" in html  # __MOD__ substituted, includes properties


class TestClickToRevealPropertyRow:
    """Click-to-reveal for property CHANGES entries: the diagram has no
    element for them, so clicking one opens the properties popover and
    highlights the matching row instead (the property analog of "click a
    node change -> reveal the node"). VI health is never diffed (no
    ``kind="health"`` entry ever reaches this path -- see
    test_diff_properties.py::TestHealthNeverDiffed), so only "property" (and
    the unrelated real diagram "structure" kind) route here. These are
    markup/wiring assertions on the emitted JS (this repo's established
    pattern for testing viewer JS without a browser -- see e.g.
    TestBuildRenderViewerPropertiesChrome.test_script_reads_dataset_...);
    the actual click/DOM behaviour was verified interactively against a
    real generated page."""

    def _diff_html(self) -> str:
        cmap = ChangeMap(changes=[], common_node_uids=[])
        before_svg = (
            "<svg id='lv-before' data-lv-properties='{\"lock_state\":"
            "\"unlocked\"}' data-lv-health='{}'>B</svg>"
        )
        after_svg = (
            "<svg id='lv-after' data-lv-properties='{\"lock_state\":"
            "\"password_protected\"}' data-lv-health='{}'>A</svg>"
        )
        return build_diff_viewer(
            cmap,
            before_svg,
            after_svg,
            title="Stub diff",
            before_label="before",
            after_label="after",
        )

    def test_metadata_change_has_no_raw_field_key(self):
        """A property CHANGES entry is an ordinary ``ElementChange`` now
        (``graph.diff._mk_metadata_change``) -- it carries a curated
        ``label`` ("lock") and a synthetic ``uid`` (``"property:lock_state"``
        -- the RAW field name, not the label), but no separate ``field`` key
        the OLD bespoke ``_metadata_change`` dict used to carry. The RAW
        field name is recovered from the uid itself (everything after the
        first ``:``), which is exactly what ``revealPropertyRow`` does (see
        ``test_reveal_function_present_and_wired_into_jump`` below) -- so no
        separate key was ever needed."""
        uid = "property:lock_state"
        cmap = ChangeMap(
            changes=[
                ElementChange(
                    uid,
                    uid,
                    "property",
                    "modified",
                    "lock",
                    detail="unlocked → password_protected",
                )
            ],
            common_node_uids=[],
        )
        before_svg = (
            "<svg id='lv-before' data-lv-properties='{\"lock_state\":"
            "\"unlocked\"}' data-lv-health='{}'>B</svg>"
        )
        after_svg = (
            "<svg id='lv-after' data-lv-properties='{\"lock_state\":"
            "\"password_protected\"}' data-lv-health='{}'>A</svg>"
        )
        html = build_diff_viewer(
            cmap,
            before_svg,
            after_svg,
            title="Stub diff",
            before_label="before",
            after_label="after",
        )
        assert '"uid": "property:lock_state"' in html
        assert '"label": "lock"' in html
        assert '"field"' not in html

    def test_popover_rows_carry_matching_data_key(self):
        """properties_panel.py's row() builds ONE .prop-row element per property
        (key + value) and stamps the raw field name onto it as data-key -- the
        join key revealPropertyRow uses -- so the change highlight is a single
        whole-row rectangle, not a box per cell."""
        html = self._diff_html()
        assert 'r.className = "prop-row"' in html
        assert "r.dataset.key = key" in html
        assert '.prop-row[data-key="' in html  # revealed/numbered by whole row

    def test_reveal_function_present_and_wired_into_jump(self):
        html = self._diff_html()
        assert "function revealPropertyRow(c)" in html
        # Opens the popover if closed.
        assert "panel.hidden=false" in html.replace(" ", "")
        # The popover key is derived straight from the change's own uid
        # ("property:lock_state" -> "lock_state"), NOT a separate c.field
        # (which no longer exists on ElementChange) -- matching the popover
        # row's own data-key (properties_panel.py's row()).
        assert "const key=(c.uid||'').split(':').slice(1).join(':');" in html
        assert "data-key=\"'+key+'\"" in html
        assert "c.field" not in html
        # jump() routes ONLY "property" kind to the popover -- NOT "health" (VI
        # health is never diffed) and NOT "structure": a structure change is a
        # REAL diagram Case/Sequence node (with bounds), so it takes the normal
        # diagram spotlight, never the ▤ popover.
        assert "if(c.kind==='property'){" in html
        assert "c.kind==='property'||c.kind==='structure'" not in html
        assert "c.kind==='health'" not in html
        assert "revealPropertyRow(c)" in html

    def test_selected_state_stronger_than_passive_changed_and_matches_diagram(self):
        """The whole-row highlight mirrors the diagram's .hl system: the PASSIVE
        changed row has NO fill -- just a thin change-coloured border RING
        (box-shadow spread), like .hl's fill-opacity:0 + stroke. The SELECTED row
        is distinctly stronger: it ADDS a --mod fill AND a PULSING ring (the
        lvselpulse animation, the HTML analog of the diagram's selpulse)."""
        html = self._diff_html()

        def _rule(sel: str) -> str:
            start = html.index(sel)
            return html[start : html.index("}", start)]

        passive = _rule(".prop-row.lvkit-prop-changed{")
        selected = _rule(".prop-row.lvkit-prop-selected{")
        # passive: no fill, a thin border ring only
        assert "background:none" in passive and "box-shadow:0 0 0 1.5px" in passive
        assert "color-mix" not in passive
        # selected: adds a --mod fill (stronger) + the pulsing ring animation
        assert "color-mix(in srgb, var(--mod) 20%" in selected
        assert "animation:lvselpulse" in selected

    def test_clear_sel_also_clears_selected_popover_row(self):
        """Re-clicking the selected row (toggle-off) and jumping to an
        unrelated change must both clear any stale .lvkit-prop-selected --
        clearSel() is the shared cleanup both paths already call."""
        html = self._diff_html()
        clear_sel_start = html.index("function clearSel(){")
        clear_sel_end = html.index("\nfunction fit(){", clear_sel_start)
        clear_sel_body = html[clear_sel_start:clear_sel_end]
        assert "lvkit-prop-selected" in clear_sel_body
