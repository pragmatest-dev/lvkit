"""The diff viewer's change-list rows, and VI strings written into its page: a
row's value is one line until the row is selected, and no string from a VI can
become an attribute, an element or a script. The browser tests are skipped as in
``tests/test_diff_viewer_browser.py``."""

from __future__ import annotations

import json
import re

import pytest

from lvkit.graph.diff import ChangeMap, ElementChange
from lvkit.render.diff_viewer import build_diff_viewer
from lvkit.render.render_viewer import build_render_viewer
from lvkit.render.script_json import script_json
from tests.test_diff_viewer_browser import _CHROME, _REPORT_JS, _REQUIRE_CHROME, _run

_needs_chrome = pytest.mark.skipif(
    _CHROME is None and not _REQUIRE_CHROME, reason="no headless Chrome"
)

_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300" '
    'width="400" height="300"></svg>'
)

_LONG = " ".join(f"word{n}" for n in range(60))
_QUOTES = """say "hi" & <b> and 'bye' &amp; done"""
_HANDLER = '" onmouseover="window.lvkitHit=1'
_SCRIPT = '</script><img src=x onerror="window.lvkitHit=1">'
_MARKER = "__THEME_SCRIPT__ and __NETLIST_TREE__"
_DETAILS = [_LONG, _QUOTES, _HANDLER, _SCRIPT, _MARKER]
_VERY_LONG = " ".join(f"word{n}" for n in range(4000))


def _page(details: list[str], more: list[ElementChange] | None = None, **kwargs) -> str:
    changes = [
        ElementChange(
            uid=str(n),
            full_id=f"vi::{n}",
            kind="constant",
            change="modified",
            label="str constant",
            detail=detail,
            bounds=(10.0, 10.0 + 30 * n, 40.0, 30.0 + 30 * n),
        )
        for n, detail in enumerate(details)
    ] + (more or [])
    labels = {"before_label": "before", "after_label": "after"}
    return build_diff_viewer(
        ChangeMap(changes=changes, common_node_uids=[]),
        _SVG,
        _SVG,
        **{**labels, **kwargs},
    )


@pytest.mark.parametrize(
    "value",
    [
        "a < b",
        _SCRIPT,
        "<!-- <script>",
        _QUOTES,
        "\\u003c \\<",
        "line\u2028paragraph\u2029end",
        {"<key>": ["<", 1, None, True]},
    ],
)
def test_script_json_round_trips_with_no_angle_bracket(value: object) -> None:
    text = script_json(value)
    assert json.loads(text) == value
    assert "<" not in text
    assert "\u2028" not in text and "\u2029" not in text


def test_a_vi_string_cannot_close_the_script_block() -> None:
    page = _page([_SCRIPT], netlist_rows=[{"text": _SCRIPT}])
    assert "<img src=x" not in page


def test_a_vi_string_that_spells_a_page_marker_is_kept() -> None:
    page = _page([_MARKER])
    changes = re.search(r"^const CHANGES = (.*);$", page, re.M)
    assert changes
    assert json.loads(changes.group(1))[0]["detail"] == _MARKER


def test_the_version_labels_are_text() -> None:
    page = _page([_LONG], before_label="a <i> & b", after_label="<img src=x onerror=1>")
    assert "BEFORE · a &lt;i&gt; &amp; b</span>" in page
    assert "AFTER · &lt;img src=x onerror=1&gt;</span>" in page
    assert "<img src=x" not in page


def test_the_versions_name_the_browser_tab() -> None:
    page = _page([_LONG], before_label="a <i> (1)", after_label="a <i> (2)")
    assert "<title>a &lt;i&gt; (1) → a &lt;i&gt; (2)</title>" in page
    same = _page([_LONG], before_label="a", after_label="a")
    assert "<title>a</title>" in same


def test_the_versions_name_the_heading() -> None:
    page = _page([_LONG], before_label="<b>.vi (1)", after_label="<b>.vi (2)")
    assert (
        '<div class="titles"><b>&lt;b&gt;.vi (1) '
        '<span class="t-arr">&#8594; &lt;b&gt;.vi (2)</span></b>'
    ) in page
    same = _page([_LONG], before_label="<b>.vi", after_label="<b>.vi")
    assert '<div class="titles"><b>&lt;b&gt;.vi</b>' in same


def test_the_title_of_a_diagram_page_is_text() -> None:
    page = build_render_viewer("<svg></svg>", title="<img src=x onerror=1>")
    assert "<img src=x" not in page
    assert "<title>&lt;img src=x onerror=1&gt;</title>" in page


def test_a_diagram_title_that_spells_a_page_marker_is_kept() -> None:
    page = build_render_viewer("<svg></svg>", title="__THEME_BTN__.vi")
    assert "<title>__THEME_BTN__.vi</title>" in page


_ROWS_JS = """
(function(){
  const row=i=>list.querySelector('.item[data-i="'+i+'"]');
  const measure=i=>{
    const d=row(i).querySelector('.detail');
    return {text:d.textContent, title:d.getAttribute('title'),
            attrs:[...d.attributes].map(a=>a.name).sort(),
            elements:d.childElementCount,
            lines:Math.round(d.clientHeight/parseFloat(getComputedStyle(d).fontSize)),
            cutAcross:d.scrollWidth>d.clientWidth,
            cutDown:d.scrollHeight>d.clientHeight+1};
  };
  const out={rows:CHANGES.map((c,i)=>measure(i)),
             details:CHANGES.map(c=>c.detail)};
  row(0).click(); out.selected=measure(0);
  row(1).click(); out.deselected=measure(0);
  list.querySelectorAll('.detail').forEach(d=>
    d.dispatchEvent(new MouseEvent('mouseover', {bubbles:true})));
  document.getElementById('treeViewBtn').click();
  out.tree=[...list.querySelectorAll('.lbl')].map(e=>e.textContent);
  out.hit=window.lvkitHit===undefined ? null : window.lvkitHit;
  out.images=document.querySelectorAll('img[src="x"]').length;
  lvkitReport(out);
})();
"""


@pytest.fixture(scope="module")
def rows(tmp_path_factory: pytest.TempPathFactory) -> dict:
    netlist = [
        {"uid": "3", "change": "modified", "kind": "node", "depth": 0, "text": _SCRIPT}
    ]
    page = tmp_path_factory.mktemp("rows") / "rows.html"
    page.write_text(
        f"{_page(_DETAILS, netlist_rows=netlist)}"
        f"<script>{_REPORT_JS}{_ROWS_JS}</script>",
        encoding="utf-8",
    )
    return _run(page)


@_needs_chrome
def test_an_unselected_row_is_one_line_cut_at_the_panel_width(rows: dict) -> None:
    long = rows["rows"][0]
    assert len(_LONG) > 300 and long["text"] == _LONG
    assert long["lines"] == 1 and long["cutAcross"]


@_needs_chrome
def test_the_selected_row_shows_its_whole_value(rows: dict) -> None:
    selected = rows["selected"]
    assert selected["lines"] > 3
    assert not selected["cutAcross"] and not selected["cutDown"]
    assert rows["deselected"]["lines"] == 1


_SELECT_JS = """
(function(){
  const row=i=>list.querySelector('.item[data-i="'+i+'"]');
  const inList=i=>{
    const r=row(i).getBoundingClientRect(), l=list.getBoundingClientRect();
    return r.top>=l.top-1 && r.bottom<=l.bottom+1;
  };
  const press=key=>dispatchEvent(new KeyboardEvent('keydown', {key}));
  const label=i=>{
    const e=row(i).querySelector('.lbl');
    return {text:e.textContent, title:e.title, cut:e.scrollWidth>e.clientWidth+1,
            lines:Math.round(e.clientHeight/parseFloat(getComputedStyle(e).fontSize))};
  };
  const last=CHANGES.length-1, out={};
  out.lastInListAtFirst=inList(last);
  out.longLabel=label(last-1);
  for(let i=0;i<=last;i++) press('n');
  out.selected=sel; out.last=last; out.lastInList=inList(last);
  press('p'); out.longLabelSelected=label(last-1); out.longLabelInList=inList(last-1);
  row(0).click();
  const d=row(0).querySelector('.detail');
  out.veryLong={height:d.clientHeight, window:innerHeight,
                scrolls:d.scrollHeight>d.clientHeight};
  out.paneRow=label(last).text;
  document.getElementById('treeViewBtn').click();
  press('n');
  out.treeLines=[...list.querySelectorAll('.item.sel .lbl')].map(e=>
    Math.round(e.clientHeight/parseFloat(getComputedStyle(e).fontSize)));
  lvkitReport(out);
})();
"""
_PANE_TERMINAL = "connector_pane:input:Tree"


@pytest.fixture(scope="module")
def selection(tmp_path_factory: pytest.TempPathFactory) -> dict:
    more = [
        ElementChange(
            uid="long-label",
            full_id="vi::long-label",
            kind="constant",
            change="added",
            label=_LONG,
        ),
        ElementChange(
            uid=_PANE_TERMINAL,
            full_id=_PANE_TERMINAL,
            kind="connector_pane",
            change="added",
            label="input Tree",
        ),
    ]
    page = tmp_path_factory.mktemp("selection") / "selection.html"
    netlist = [
        {"uid": "1", "change": "modified", "kind": "node", "depth": 0, "text": _LONG}
    ]
    page.write_text(
        f"{_page([_VERY_LONG] + ['value'] * 60, more, netlist_rows=netlist)}"
        f"<script>{_REPORT_JS}{_SELECT_JS}</script>",
        encoding="utf-8",
    )
    return _run(page)


@_needs_chrome
def test_selecting_a_row_with_the_keyboard_brings_it_into_view(selection: dict) -> None:
    assert not selection["lastInListAtFirst"]
    assert selection["selected"] == selection["last"]
    assert selection["lastInList"] and selection["longLabelInList"]


@_needs_chrome
def test_the_selected_row_shows_its_whole_label(selection: dict) -> None:
    label = selection["longLabel"]
    assert label["text"] == f"○ {_LONG} added" and label["title"] == _LONG
    assert label["lines"] == 1 and label["cut"]
    selected = selection["longLabelSelected"]
    assert selected["lines"] > 3 and not selected["cut"]


@_needs_chrome
def test_a_connector_pane_change_names_its_terminal(selection: dict) -> None:
    assert selection["paneRow"] == "▭ input Tree added"


@_needs_chrome
def test_a_very_long_value_scrolls_inside_its_row(selection: dict) -> None:
    value = selection["veryLong"]
    assert value["height"] <= value["window"] / 2 + 1
    assert value["scrolls"]


@_needs_chrome
def test_a_selected_tree_row_stays_one_line(selection: dict) -> None:
    assert selection["treeLines"] == [1]


@_needs_chrome
def test_a_value_is_text_in_the_row_and_in_its_tooltip(rows: dict) -> None:
    assert rows["details"] == _DETAILS
    for row, detail in zip(rows["rows"], _DETAILS, strict=True):
        assert row["text"] == detail
        assert row["title"] == detail
        assert row["attrs"] == ["class", "title"]
        assert row["elements"] == 0


@_needs_chrome
def test_no_vi_string_runs_as_script(rows: dict) -> None:
    assert rows["hit"] is None
    assert rows["images"] == 0
    assert any(_SCRIPT in text for text in rows["tree"])
