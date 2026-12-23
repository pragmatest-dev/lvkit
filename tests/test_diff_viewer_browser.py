"""The diff viewer and the rendered diagram's own frame selector, driven in a
real headless Chrome: a frame is addressed by position, the other pane follows
the frame matching, and a person reads labels. Skipped on a machine without
Chrome (see ``tests/browser.py`` for where it is looked for),
unless ``LVKIT_REQUIRE_CHROME`` is set, which makes a missing Chrome a
failure."""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from lvkit.graph import InMemoryVIGraph
from lvkit.render import render_vi
from lvkit.vi_diff import diff_vi_files
from tests.browser import find_chrome
from tests.diff_viewer_cases import (
    AFTER,
    BEFORE,
    WRAPPED_AFTER,
    WRAPPED_BEFORE,
    Case,
    write_versions,
)
from tests.fp_diff_cases import write_panel_versions

_CHROME = find_chrome()
_REQUIRE_CHROME = bool(os.environ.get("LVKIT_REQUIRE_CHROME"))
pytestmark = pytest.mark.skipif(
    _CHROME is None and not _REQUIRE_CHROME, reason="no headless Chrome"
)

# Appended to the page: runs once the viewer's own scripts have, records what
# each step leaves selected and shown, and writes it into the page as JSON.
_REPORT_JS = """
function lvkitReport(out){
  const pre=document.createElement("pre");
  pre.id="lvkit-result";
  pre.textContent=JSON.stringify(out);
  document.body.appendChild(pre);
}
"""

_SNAPSHOT_JS = (
    _REPORT_JS
    + """
function lvkitSnap(){
  const shown=p=>[...p.querySelectorAll('.lv-frame:not(.lv-label)')]
    .filter(g=>!g.classList.contains('lv-frame-hidden')).map(g=>g.dataset.path);
  const labels=p=>[...p.querySelectorAll('.lv-frame.lv-label')]
    .filter(g=>!g.classList.contains('lv-frame-hidden'))
    .map(g=>g.querySelector('text').textContent);
  return {before:{...PST.before.sel}, after:{...PST.after.sel},
          beforeShown:shown(beforePane), afterShown:shown(afterPane),
          beforeLabels:labels(beforePane), afterLabels:labels(afterPane)};
}
function lvkitIndex(uid){ return CHANGES.findIndex(c=>c.uid===uid); }
function lvkitDots(){
  const dots=p=>[...p.querySelectorAll('.frame-opt-dot')].map(d=>{
    const o=d.closest('.lv-option');
    return o.dataset.lvStruct+':'+o.dataset.lvValue+':'+d.getAttribute('class');
  }).sort();
  return {before:dots(beforePane), after:dots(afterPane)};
}
"""
)

_DIFF_STEPS_JS = """
(function(){
  const out={initial:lvkitSnap(), dots:lvkitDots()};
  const option=beforePane.querySelector(
    '.lv-menu[data-lv-struct="600"] .lv-option[data-lv-value="0"]');
  out.optionValue=option ? option.dataset.lvValue : null;
  setFrame('600', option.dataset.lvValue, true); out.pickBefore0=lvkitSnap();
  setFrame('600', '1', true); out.pickBefore1=lvkitSnap();
  setFrame('600', '0', false); out.pickAfterAdded=lvkitSnap();
  stepFrame(afterPane, '600', 1); out.stepAfter=lvkitSnap();
  const added520=lvkitIndex('520');
  out.parked={offframe:rects[added520].classList.contains('offframe'),
              row:list.querySelector('.item[data-i="'+added520+'"]')
                .classList.contains('dimmed')};
  setFrame('600', '0', false);
  out.unparked={offframe:rects[added520].classList.contains('offframe')};
  setFrame('600', '1', true);
  setFrame('650', '0', true); out.nestedBefore=lvkitSnap();
  setFrame('655', '1', false); out.nestedAfter=lvkitSnap();
  jump(lvkitIndex('685')); out.reveal=lvkitSnap();
  jump(lvkitIndex('675')); out.revealRemoved=lvkitSnap();
  setFrame('655', '0', false);
  jump(lvkitIndex('690')); out.revealRemovedFrame=lvkitSnap();
  lvkitReport(out);
})();
"""

_DEEP_LINK_JS = """
(function(){
  lvkitReport({deep:lvkitSnap()});
})();
"""

_DOTS_JS = """
(function(){
  lvkitReport({dots:lvkitDots()});
})();
"""


def _run(page: Path, fragment: str = "") -> dict:
    if _CHROME is None:
        pytest.fail("LVKIT_REQUIRE_CHROME is set but no Chrome was found")
    done = subprocess.run(
        [
            _CHROME,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--window-size=1600,1200",
            "--virtual-time-budget=10000",
            "--dump-dom",
            page.as_uri() + fragment,
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
        encoding="utf-8",
    )
    found = re.search(r'<pre id="lvkit-result">(.*?)</pre>', done.stdout, re.S)
    assert found, done.stderr[-2000:]
    return json.loads(html.unescape(found.group(1)))


def _viewer(
    tmp_path: Path, script: str, before: Case = BEFORE, after: Case = AFTER
) -> Path:
    paths = write_versions(tmp_path, before, after)
    body = diff_vi_files(*paths, fmt="html", warm_index=False)
    assert body is not None
    page = tmp_path / "viewer.html"
    page.write_text(
        f"{body.body}<script>{_SNAPSHOT_JS}{script}</script>", encoding="utf-8"
    )
    return page


@pytest.fixture(scope="module")
def steps(tmp_path_factory: pytest.TempPathFactory) -> dict:
    return _run(_viewer(tmp_path_factory.mktemp("viewer"), _DIFF_STEPS_JS))


def test_the_panes_open_on_their_first_frames(steps: dict) -> None:
    assert steps["initial"]["before"] == {"600": "0", "650": "0"}
    assert steps["initial"]["after"] == {"600": "0", "655": "0"}
    assert steps["optionValue"] == "0"


def test_a_frame_picked_in_one_pane_shows_its_partner_after_an_inserted_frame(
    steps: dict,
) -> None:
    # Before frame "1" (position 0) is after frame "1" (position 1): the after
    # version has a new frame "5" in front of it.
    assert steps["pickBefore0"]["before"]["600"] == "0"
    assert steps["pickBefore0"]["after"]["600"] == "1"
    assert "1" in steps["pickBefore0"]["beforeLabels"]
    assert "1" in steps["pickBefore0"]["afterLabels"]


def test_a_renamed_frame_shows_its_partner(steps: dict) -> None:
    # Before frame "2" (position 1) was renamed "3" (after position 2).
    assert steps["pickBefore1"]["before"]["600"] == "1"
    assert steps["pickBefore1"]["after"]["600"] == "2"
    assert "2" in steps["pickBefore1"]["beforeLabels"]
    assert "3" in steps["pickBefore1"]["afterLabels"]


def test_an_added_frame_leaves_the_other_pane_where_it_is(steps: dict) -> None:
    assert steps["pickAfterAdded"]["after"]["600"] == "0"
    assert steps["pickAfterAdded"]["before"]["600"] == "1"
    assert "5" in steps["pickAfterAdded"]["afterLabels"]
    # Stepping the after pane on to its frame "1" brings before back to "1".
    assert steps["stepAfter"]["after"]["600"] == "1"
    assert steps["stepAfter"]["before"]["600"] == "0"


def test_a_change_in_a_frame_not_shown_is_parked(steps: dict) -> None:
    # Node 520 is in after frame "5"; with frame "1" shown it is ghosted and
    # its list row dimmed, and showing frame "5" again brings it back.
    assert steps["parked"] == {"offframe": True, "row": True}
    assert steps["unparked"] == {"offframe": False}


def test_a_structure_with_a_new_uid_syncs_both_ways(steps: dict) -> None:
    # The nested case is 650 in the before version and 655 in the after
    # version; the diff matched it, so each pane addresses it by its own uid.
    assert steps["nestedBefore"]["before"]["650"] == "0"
    assert steps["nestedBefore"]["after"]["655"] == "0"
    assert steps["nestedAfter"]["after"]["655"] == "1"
    assert steps["nestedAfter"]["before"]["650"] == "1"
    assert "7" in steps["nestedBefore"]["afterLabels"]
    assert "8" in steps["nestedAfter"]["beforeLabels"]


def test_revealing_a_change_in_a_nested_case_opens_both_panes(steps: dict) -> None:
    reveal = steps["reveal"]  # node 685, added in nested frame "7"
    assert (reveal["after"]["600"], reveal["after"]["655"]) == ("2", "0")
    assert (reveal["before"]["600"], reveal["before"]["650"]) == ("1", "0")
    assert "600:2;655:0" in reveal["afterShown"]
    assert "600:1;650:0" in reveal["beforeShown"]
    assert {"3", "7"} <= set(reveal["afterLabels"])
    assert {"2", "7"} <= set(reveal["beforeLabels"])


def test_revealing_a_removed_change_opens_its_partner_frames(steps: dict) -> None:
    # Node 675 was removed from nested frame "8": the after pane goes to the
    # same frames through the pairing.
    reveal = steps["revealRemoved"]
    assert (reveal["before"]["600"], reveal["before"]["650"]) == ("1", "1")
    assert (reveal["after"]["600"], reveal["after"]["655"]) == ("2", "1")
    # Node 690 was in nested frame "9", which the after version removed: the
    # after pane goes as far as the pairing reaches and keeps its nested frame.
    reveal = steps["revealRemovedFrame"]
    assert (reveal["before"]["600"], reveal["before"]["650"]) == ("1", "2")
    assert (reveal["after"]["600"], reveal["after"]["655"]) == ("2", "0")


def test_a_deep_link_frame_is_addressed_in_the_after_pane(tmp_path: Path) -> None:
    deep = _run(_viewer(tmp_path, _DEEP_LINK_JS), "#frame=600:2")["deep"]
    assert deep["after"]["600"] == "2"
    assert deep["before"]["600"] == "1"


def test_menu_dots_mark_each_panes_own_frame(steps: dict) -> None:
    dots = steps["dots"]
    assert "600:0:frame-opt-dot added" in dots["after"]  # frame "5" and node 520
    assert "600:2:frame-opt-dot modified" in dots["after"]  # frame "3"
    assert "600:1:frame-opt-dot modified" in dots["before"]  # its partner "2"
    assert "650:2:frame-opt-dot removed" in dots["before"]  # frame "9"


def test_menu_dots_follow_a_case_wrapped_in_a_new_case(tmp_path: Path) -> None:
    # The renamed frame "2" -> "3" sits in case 600, which the after version
    # wraps in a new case 700: each pane marks its own side of the change.
    dots = _run(_viewer(tmp_path, _DOTS_JS, WRAPPED_BEFORE, WRAPPED_AFTER))["dots"]
    assert "600:1:frame-opt-dot modified" in dots["after"]
    assert "600:1:frame-opt-dot modified" in dots["before"]


_RENDER_STEPS_JS = """
(function(){
  const root=document.querySelector('svg');
  const shown=()=>[...root.querySelectorAll('.lv-frame:not(.lv-label)')]
    .filter(g=>!g.classList.contains('lv-frame-hidden')).map(g=>g.dataset.path);
  const labels=()=>[...root.querySelectorAll('.lv-frame.lv-label')]
    .filter(g=>!g.classList.contains('lv-frame-hidden'))
    .map(g=>g.querySelector('text').textContent);
  const click=el=>el.dispatchEvent(new MouseEvent('click', {bubbles:true}));
  const out={initial:{shown:shown(), labels:labels()}};
  click(root.querySelector('[data-lv-action="next"][data-lv-struct="600"]'));
  out.next={shown:shown(), labels:labels()};
  click(root.querySelector(
    '.lv-option[data-lv-struct="600"][data-lv-value="0"]'));
  out.option={shown:shown(), labels:labels()};
  lvkitReport(out);
})();
"""


def test_the_rendered_selector_steps_frames_and_shows_their_labels(
    tmp_path: Path,
) -> None:
    before, _ = write_versions(tmp_path)
    graph = InMemoryVIGraph()
    graph.load_vi(before, layout=True)
    svg = render_vi(graph, graph.list_vis()[0])
    assert svg is not None
    page = tmp_path / "render.html"
    script = f"{_REPORT_JS}{_RENDER_STEPS_JS}"
    page.write_text(
        f"<html><body>{svg}<script>{script}</script></body></html>", encoding="utf-8"
    )
    out = _run(page)
    assert "600:0" in out["initial"]["shown"] and "1" in out["initial"]["labels"]
    assert "600:1" in out["next"]["shown"] and "2" in out["next"]["labels"]
    assert "600:1" not in out["option"]["shown"]
    assert "600:0" in out["option"]["shown"]


# ── The Front Panel tab ──────────────────────────────────────────────────────
# Changes of tests/fp_diff_cases.py, in list order: the connector pane's input
# ``x`` (block diagram), the control ``x`` (both pictures: retyped and moved) and
# the control ``b`` on the tab page that is not shown (front panel).

_PANEL_SNAP_JS = """
function lvkitPanelSnap(){
  const shown=w=>!w.classList.contains('pic-off');
  return {picture:CUR.name,
          bdShown:shown(FIRST.beforeWrap), fpShown:shown(SECOND.beforeWrap),
          fpPage:{before:SECOND.PST.before.sel['100'],
                  after:SECOND.PST.after.sel['100']},
          sel:sel};
}
function lvkitChange(uid){ return CHANGES.findIndex(c=>c.uid===uid); }
function lvkitKey(k){ dispatchEvent(new KeyboardEvent('keydown',{key:k})); }
"""

_PANEL_STEPS_JS = """
(function(){
  const out={initial:lvkitPanelSnap()};
  const bd=lvkitChange('connector_pane:input:x'), both=lvkitChange('5030'),
        fp=lvkitChange('fp:50');
  out.order=[bd,both,fp];
  jump(bd); out.bd=lvkitPanelSnap();
  lvkitKey('n'); out.nBoth=lvkitPanelSnap();      // in both pictures: stays
  lvkitKey('n'); out.nPanel=lvkitPanelSnap();     // panel only: switches
  lvkitKey('p'); out.pBoth=lvkitPanelSnap();      // in both pictures: stays
  lvkitKey('p'); out.pBack=lvkitPanelSnap();      // block diagram only: back
  window.lvShowPicture('front-panel'); jump(both); out.bothOnPanel=lvkitPanelSnap();
  window.lvShowPicture('block-diagram'); jump(both); out.bothOnDiagram=lvkitPanelSnap();
  out.marks=[...list.querySelectorAll('.item .pic')].map(e=>e.textContent);
  lvkitReport(out);
})();
"""

_PANEL_LINK_JS = """
(function(){ lvkitReport({deep:lvkitPanelSnap()}); })();
"""


def _panel_viewer(tmp_path: Path, script: str, hidden_b: bool = False) -> Path:
    paths = write_panel_versions(tmp_path, hidden_b)
    body = diff_vi_files(*paths, fmt="html", warm_index=False)
    assert body is not None
    page = tmp_path / "panel.html"
    page.write_text(
        f"{body.body}<script>{_REPORT_JS}{_PANEL_SNAP_JS}{script}</script>",
        encoding="utf-8",
    )
    return page


@pytest.fixture(scope="module")
def panel_steps(tmp_path_factory: pytest.TempPathFactory) -> dict:
    return _run(_panel_viewer(tmp_path_factory.mktemp("panel"), _PANEL_STEPS_JS))


def test_the_viewer_opens_on_the_block_diagram(panel_steps: dict) -> None:
    initial = panel_steps["initial"]
    assert initial["picture"] == "block-diagram"
    assert (initial["bdShown"], initial["fpShown"]) == (True, False)
    assert panel_steps["order"] == [0, 1, 2]


def test_next_and_previous_switch_the_tab_when_the_change_is_in_one_picture(
    panel_steps: dict,
) -> None:
    assert panel_steps["bd"]["picture"] == "block-diagram"
    assert panel_steps["nBoth"]["picture"] == "block-diagram"
    assert panel_steps["nPanel"]["picture"] == "front-panel"
    assert panel_steps["pBoth"]["picture"] == "front-panel"
    assert panel_steps["pBack"]["picture"] == "block-diagram"
    assert panel_steps["pBack"]["bdShown"] and not panel_steps["pBack"]["fpShown"]


def test_a_change_in_both_pictures_stays_on_the_tab_shown(panel_steps: dict) -> None:
    assert panel_steps["bothOnPanel"]["picture"] == "front-panel"
    assert panel_steps["bothOnDiagram"]["picture"] == "block-diagram"


def test_a_change_on_a_tab_page_not_shown_reveals_the_page(panel_steps: dict) -> None:
    page = panel_steps["nPanel"]["fpPage"]
    assert page == {"before": "1", "after": "1"}
    assert panel_steps["initial"]["fpPage"] == {"before": "0", "after": "0"}


def test_each_list_row_names_its_pictures(panel_steps: dict) -> None:
    assert panel_steps["marks"] == ["BD", "BD/FP", "FP"]


def test_a_deep_link_to_a_panel_change_opens_the_front_panel(tmp_path: Path) -> None:
    deep = _run(_panel_viewer(tmp_path, _PANEL_LINK_JS), "#c=3")["deep"]
    assert deep["picture"] == "front-panel"
    assert deep["fpPage"]["after"] == "1"
    assert deep["sel"] == 2


def test_a_deep_link_to_a_tab_opens_it_with_no_change_selected(
    tmp_path: Path,
) -> None:
    deep = _run(_panel_viewer(tmp_path, _PANEL_LINK_JS), "#tab=front-panel")["deep"]
    assert deep["picture"] == "front-panel"
    assert deep["fpPage"] == {"before": "0", "after": "0"}
    assert deep["sel"] < 0


# ── Fit on the Front Panel tab ───────────────────────────────────────────────

_PANEL_FIT_JS = """
(function(){
  const btn=document.getElementById('lvHiddenBtn');
  window.lvShowPicture('front-panel');
  const svg=SECOND.beforePane.querySelector('svg');
  const frame=()=>{
    const vp=scrollTargets()[0], r=panelFitRect(), k=fitScale()*zoom;
    return {rect:r, w:k*(r[2]-r[0]), h:k*(r[3]-r[1]),
            vpW:vp.clientWidth-2*PADPANE, vpH:vp.clientHeight-2*PADPANE,
            viewBox:svg.getAttribute('viewBox')};
  };
  const out={window:svg.getAttribute('data-lv-window'),
             extent:svg.getAttribute('data-lv-extent')};
  out.first=frame();
  fit(); out.off=frame();
  btn.click(); out.on=frame();
  btn.click(); out.offAgain=frame();
  window.lvShowPicture('block-diagram'); fit(); out.bdZoom=zoom;
  lvkitReport(out);
})();
"""


def test_fit_on_the_front_panel_frames_the_window_or_every_object(
    tmp_path: Path,
) -> None:
    out = _run(_panel_viewer(tmp_path, _PANEL_FIT_JS))
    window = [float(v) for v in out["window"].split()]
    extent = [float(v) for v in out["extent"].split()]
    assert out["off"]["rect"] == window and out["offAgain"]["rect"] == window
    assert out["on"]["rect"] == extent
    assert extent != window
    # the tab opens framed on the window, as Fit frames it (a scroll bar shown
    # while the tab first lays out may take its width off the viewport)
    assert out["first"]["rect"] == window
    for step in (out["first"], out["off"], out["on"], out["offAgain"]):
        # the rectangle fills the viewport on its tighter side and fits on the other
        assert step["w"] <= step["vpW"] + 1 and step["h"] <= step["vpH"] + 1
        assert max(step["w"] / step["vpW"], step["h"] / step["vpH"]) > 0.95 - (
            0.05 if step is out["first"] else 0
        )
    assert out["offAgain"]["viewBox"] == out["off"]["viewBox"]
    assert out["bdZoom"] == 1


# ── A change on an object that starts hidden ─────────────────────────────────

_HIDDEN_CHANGE_JS = """
(function(){
  const i=CHANGES.findIndex(c=>c.fp_uid==='50');
  window.lvShowPicture('front-panel');
  const svg=SECOND.afterPane.querySelector('svg');
  const shown=el=>!!el && getComputedStyle(el).display!=='none';
  const on=()=>svg.classList.contains('lv-show-hidden');
  const row=document.querySelector('#list .item[data-i="'+i+'"] .detail');
  const out={row:row.getAttribute('title'), off:shown(SECOND.rects[i]),
             hiddenOn:on()};
  jump(i);
  out.on=shown(SECOND.rects[i]); out.hiddenAfter=on();
  lvkitReport(out);
})();
"""

# The view made far wider than the panel, so a width fit alone would draw the
# panel several times its true size.
_WIDE_VIEW_JUMP_JS = """
(function(){
  // No frames are drawn here: run frame callbacks on timers so the glide ends.
  window.requestAnimationFrame=cb=>setTimeout(()=>cb(performance.now()), 16);
  stage.style.minWidth='6000px';
  window.lvShowPicture('front-panel');
  const z0=zoom;
  jump(CHANGES.findIndex(c=>c.fp_uid==='30'));
  (function settled(){   // the jump glides to its zoom; read it at the end
    if(glideRAF) return requestAnimationFrame(settled);
    const v=scrollTargets()[0], r=panelFitRect();
    const W=v.clientWidth-2*PADPANE, H=v.clientHeight-2*PADPANE;
    lvkitReport({scale:fitScale()*zoom, widthFit:fitScale(), moved:zoom!==z0,
                 picture:CUR.name,
                 windowScale:Math.min(W/(r[2]-r[0]), H/(r[3]-r[1]))});
  })();
})();
"""


def test_a_hidden_objects_change_shows_with_show_hidden(tmp_path: Path) -> None:
    """``b`` starts hidden: its row says so, its highlight is not drawn until Show
    hidden is on, and opening its change turns Show hidden on."""
    out = _run(_panel_viewer(tmp_path, _HIDDEN_CHANGE_JS, hidden_b=True))
    assert "b (starts hidden)" in out["row"]
    assert (out["hiddenOn"], out["off"]) == (False, False)
    assert (out["hiddenAfter"], out["on"]) == (True, True)


def test_opening_a_panel_change_keeps_the_panel_at_its_window_size(
    tmp_path: Path,
) -> None:
    """A jump never draws the panel larger than its true size, or than the scale
    that frames its window when that is larger."""
    out = _run(_panel_viewer(tmp_path, _WIDE_VIEW_JUMP_JS))
    assert out["picture"] == "front-panel" and out["moved"]
    assert out["widthFit"] > 2
    assert out["scale"] <= max(1.0, out["windowScale"]) + 1e-6


# ── Two saves whose windows differ ───────────────────────────────────────────

_WINDOW_ALIGN_JS = """
(function(){
  window.lvShowPicture('front-panel');
  const at=pane=>{
    const svg=pane.querySelector('svg'), o=pane.getBoundingClientRect(),
          r=svg.querySelector('[data-fp-uid="100"]').getBoundingClientRect();
    return {x:r.left-o.left+pane.scrollLeft, y:r.top-o.top+pane.scrollTop,
            w:r.width, h:r.height,
            window:svg.getAttribute('data-lv-window')};
  };
  lvkitReport({before:at(SECOND.beforePane), after:at(SECOND.afterPane)});
})();
"""


def test_two_saves_with_different_windows_line_up_by_content(
    tmp_path: Path,
) -> None:
    """The after save has the window moved, resized and scrolled: a control it did
    not change is at the same place in both panes, and the window boxes differ."""
    paths = write_panel_versions(tmp_path)
    after_panel = tmp_path / "after" / "Panel_FPHb.xml"
    after_panel.write_text(
        after_panel.read_text(encoding="utf-8").replace(
            "<bounds>(0, 0, 500, 500)</bounds>",
            "<bounds>(46, 0, 496, 430)</bounds><origin>(20, 10)</origin>",
            1,
        ),
        encoding="utf-8",
    )
    body = diff_vi_files(*paths, fmt="html", warm_index=False)
    assert body is not None
    page = tmp_path / "windows.html"
    page.write_text(
        f"{body.body}<script>{_REPORT_JS}{_WINDOW_ALIGN_JS}</script>",
        encoding="utf-8",
    )
    out = _run(page)
    before, after = out["before"], out["after"]
    assert before["window"] != after["window"]
    assert abs(before["x"] - after["x"]) < 1 and abs(before["y"] - after["y"]) < 1
    assert abs(before["w"] - after["w"]) < 1 and abs(before["h"] - after["h"]) < 1


# ── A changed wire's band ────────────────────────────────────────────────────

_BAND_JS = """
(function(){
  const bands=p=>[...p.querySelectorAll('g.hl.wirepath')].map(g=>{
    const kids=[...g.children], min=kids[kids.length-1];
    const wide=kids.length>1?kids[0]:null, shown=getComputedStyle(g);
    return {cls:g.getAttribute('class'), opacity:shown.opacity,
            wide:wide?wide.getAttribute('stroke-width'):null,
            wideEffect:wide?wide.getAttribute('vector-effect'):null,
            min:getComputedStyle(min).strokeWidth,
            minEffect:min.getAttribute('vector-effect')};
  });
  const badges=p=>[...p.querySelectorAll('.hl-num')].map(t=>t.textContent);
  const wireChanges=CHANGES.map((c,i)=>({c,i})).filter(x=>x.c.kind==='wire');
  const drawn=(p,u)=>{
    const e=p.querySelector('svg path[data-sink="'+u+'"]');
    return e?parseFloat(e.getAttribute('stroke-width')):null;
  };
  lvkitReport({before:bands(beforePane), after:bands(afterPane),
    beforeBadges:badges(beforePane), afterBadges:badges(afterPane),
    widths:wireChanges.map(x=>[x.c.change,drawn(afterPane,x.c.uid),
      drawn(beforePane,x.c.path_before_sink||x.c.uid)]),
    removedInBefore:wireChanges.filter(x=>x.c.change==='removed')
      .map(x=>beforePane.contains(rects[x.i])),
    numStroke:getComputedStyle(document.querySelector('.hl-num')).strokeWidth});
})();
"""


def _band_page(tmp_path: Path, before: Path, after: Path) -> Path:
    body = diff_vi_files(before, after, fmt="html", warm_index=False)
    assert body is not None
    page = tmp_path / "bands.html"
    page.write_text(
        f"{body.body}<script>{_REPORT_JS}{_BAND_JS}</script>", encoding="utf-8"
    )
    return page


def test_a_modified_wire_is_banded_in_each_pane_at_rest(tmp_path: Path) -> None:
    case = Path(__file__).parent / "corpus" / "issues" / "376"
    page = _band_page(tmp_path, case / "A" / "case.vi", case / "B" / "case.vi")
    out = _run(page, "#frame=20:1")  # the frame the wire is rewired in
    _, width, width_before = out["widths"][0]
    assert width == width_before == 1.2  # the stroke the renderer draws the wire at
    for side in ("before", "after"):
        (band,) = out[side]
        assert band["cls"] == "hl wirepath modified"
        assert float(band["wide"]) == width + 3 == width_before + 3
        assert band["wideEffect"] is None
        assert band["min"] == "4px"
        assert band["minEffect"] == "non-scaling-stroke"
        assert band["opacity"] == "0.75"
    assert out["beforeBadges"] == ["1"] and out["afterBadges"] == ["1"]
    assert out["numStroke"] == "2px"


@pytest.mark.needs_samples
def test_a_removed_wire_is_banded_in_the_before_pane(
    tmp_path: Path, vi_diff_pair
) -> None:
    out = _run(_band_page(tmp_path, vi_diff_pair.base, vi_diff_pair.head))
    assert out["removedInBefore"] and all(out["removedInBefore"])
    assert any(change == "removed" for change, *_ in out["widths"])


# ── Hide cosmetic ────────────────────────────────────────────────────────────
# Of the changes above, only the moved ``b`` (index 2) is cosmetic.

_COSMETIC_JS = """
(function(){
  const btn=document.getElementById('cosmeticBtn');
  const next=document.getElementById('next'), prev=document.getElementById('prev');
  const vis=e=>getComputedStyle(e).display!=='none';
  const rows=()=>[...list.querySelectorAll('.item[data-i]')].filter(vis)
    .map(e=>+e.dataset.i).sort();
  const panelHeading=()=>[...list.querySelectorAll('.tnode.branch>.item')]
    .some(e=>e.textContent.includes('Front Panel') && e.getClientRects().length>0);
  const both=()=>{
    setListMode('flat'); const flat=rows();
    setListMode('tree'); const tree=rows(), heading=panelHeading();
    setListMode('flat');
    const ghost=SECOND.ghosts[2];      // the panel picture's own marks
    const marks=[SECOND.rects[2], SECOND.nums[2], ghost.r, ghost.t].filter(Boolean);
    return {flat, tree, heading, marks:[...new Set(marks.map(vis))],
            pressed:btn.getAttribute('aria-pressed')};
  };
  const out={button:vis(btn)};
  btn.click(); out.hidden=both();
  btn.click(); out.shown=both();
  btn.click();
  jump(1); next.click(); out.nextAtEnd=sel;
  clearSel(); prev.click(); out.prevFromNone=sel;
  // a hidden first change: Prev from the change after it has nowhere to go
  clearSel(); CHANGES[0].cosmetic=true; jump(1); prev.click(); out.prevAtStart=sel;
  lvkitReport(out);
})();
"""


@pytest.fixture(scope="module")
def cosmetic_steps(tmp_path_factory: pytest.TempPathFactory) -> dict:
    return _run(_panel_viewer(tmp_path_factory.mktemp("cosmetic"), _COSMETIC_JS))


def test_hide_cosmetic_hides_rows_in_both_lists(cosmetic_steps: dict) -> None:
    assert cosmetic_steps["button"]
    hidden, shown = cosmetic_steps["hidden"], cosmetic_steps["shown"]
    assert (hidden["flat"], hidden["tree"]) == ([0, 1], [0, 1])
    assert (shown["flat"], shown["tree"]) == ([0, 1, 2], [0, 1, 2])
    assert (hidden["pressed"], shown["pressed"]) == ("true", "false")


def test_hide_cosmetic_hides_a_heading_left_with_no_rows(cosmetic_steps: dict) -> None:
    assert cosmetic_steps["shown"]["heading"]
    assert not cosmetic_steps["hidden"]["heading"]


def test_hide_cosmetic_hides_the_marks_in_both_panes(cosmetic_steps: dict) -> None:
    assert cosmetic_steps["shown"]["marks"] == [True]
    assert cosmetic_steps["hidden"]["marks"] == [False]


def test_next_and_previous_never_select_a_hidden_change(cosmetic_steps: dict) -> None:
    assert cosmetic_steps["nextAtEnd"] == 1
    assert cosmetic_steps["prevFromNone"] == 0
    assert cosmetic_steps["prevAtStart"] == 1
