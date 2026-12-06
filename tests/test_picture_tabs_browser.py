"""The tabbed viewer page (a VI's Block Diagram / Front Panel tab) driven in a real
headless Chrome: a tab swaps the pictures and each keeps its own zoom, a click on a
tab control's tab shows that page's objects, and the hidden-objects button shows
the hidden objects and frames everything drawn. Skipped on a machine without Chrome
(see ``tests/browser.py``), unless ``LVKIT_REQUIRE_CHROME`` is set, which makes a
missing Chrome a failure."""

from __future__ import annotations

import html
import json
import os
import re
import subprocess

import pytest

from lvkit.parser.models import ParsedFPControl, ParsedFrontPanel
from lvkit.render.combined import render_combined_svg
from lvkit.render.front_panel import render_front_panel_svg
from lvkit.render.render_viewer import build_tabbed_viewer
from tests.browser import find_chrome

from .test_front_panel_hidden import _tab_panel

_CHROME = find_chrome()
_REQUIRE_CHROME = bool(os.environ.get("LVKIT_REQUIRE_CHROME"))
pytestmark = pytest.mark.skipif(
    _CHROME is None and not _REQUIRE_CHROME, reason="no headless Chrome"
)

_BLOCK_DIAGRAM = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 300" '
    'width="1200" height="300"><rect x="10" y="10" width="1180" height="280" '
    'fill="none" stroke="black"/></svg>'
)

_STEPS_JS = """
(function(){
  const $=s=>document.querySelector(s);
  const bd=$('.lv-picture[data-lv-picture="block-diagram"]');
  const fp=$('.lv-picture[data-lv-picture="front-panel"]');
  const tab=n=>$('.lv-picture-tab[data-lv-picture="'+n+'"]');
  const btn=document.getElementById('lvHiddenBtn');
  const panel=fp.querySelector('svg');
  const shownPages=()=>[...panel.querySelectorAll('.lv-frame')]
    .filter(g=>!g.classList.contains('lv-frame-hidden')).map(g=>g.dataset.path);
  const pages=()=>shownPages().filter((p,i,a)=>a.indexOf(p)===i).sort();
  const snap=()=>({bdHidden:bd.hidden, fpHidden:fp.hidden, zoom:zoom,
    selected:[...document.querySelectorAll('.lv-picture-tab')]
      .filter(t=>t.getAttribute('aria-selected')==='true')
      .map(t=>t.dataset.lvPicture),
    hiddenBtnHidden:btn.hidden});
  const out={initial:snap()};
  $('#zoomIn').click(); $('#zoomIn').click();
  out.bdZoomed=snap();
  tab('front-panel').click();
  out.onPanel=snap();
  out.onPanel.panelWidth=panel.style.width;
  $('#zoomIn').click();
  out.panelZoomed=snap();
  tab('block-diagram').click();
  out.backOnDiagram=snap();
  tab('front-panel').click();
  out.backOnPanel=snap();
  out.pagesBefore=pages();
  panel.querySelector('[data-lv-struct="50"][data-lv-value="0"]')
    .dispatchEvent(new MouseEvent('click',{bubbles:true}));
  out.pagesAfterClick=pages();
  const vb=()=>panel.getAttribute('viewBox');
  out.off={pressed:btn.getAttribute('aria-pressed'),
    shown:panel.classList.contains('lv-show-hidden'), viewBox:vb(),
    fit:panel.getAttribute('data-lv-fit'),
    window:panel.getAttribute('data-lv-window'),
    extent:panel.getAttribute('data-lv-extent')};
  btn.click();
  const k=fitScale()*zoom;
  const ext=panel.getAttribute('data-lv-extent').split(' ').map(Number);
  out.on={pressed:btn.getAttribute('aria-pressed'),
    shown:panel.classList.contains('lv-show-hidden'), viewBox:vb(),
    fit:panel.getAttribute('data-lv-fit'),
    fitW:k*(ext[2]-ext[0]), fitH:k*(ext[3]-ext[1]),
    stageW:stage.clientWidth-32, stageH:stage.clientHeight-32};
  btn.click();
  out.offAgain={pressed:btn.getAttribute('aria-pressed'),
    shown:panel.classList.contains('lv-show-hidden'), viewBox:vb(),
    fit:panel.getAttribute('data-lv-fit')};
  const pre=document.createElement('pre'); pre.id='lvkit-result';
  pre.textContent=JSON.stringify(out); document.body.appendChild(pre);
})();
"""


def _panel_svg() -> str:
    """The tab-control panel with one hidden control far outside the window."""
    panel = _tab_panel()
    hidden = ParsedFPControl(
        uid="70",
        name="Secret",
        control_type="stdBool",
        bounds=(500, 600, 540, 700),
        starts_hidden=True,
    )
    assert panel.layout is not None
    panel.layout.objects.append(hidden)
    wide = ParsedFrontPanel(
        controls=[*panel.controls, hidden],
        panel_bounds=panel.panel_bounds,
        layout=panel.layout,
    )
    return render_front_panel_svg(wide, title="Tabs")


@pytest.fixture(scope="module")
def steps(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if _CHROME is None:
        pytest.fail("LVKIT_REQUIRE_CHROME is set but no Chrome was found")
    page = tmp_path_factory.mktemp("tabs") / "viewer.html"
    body = build_tabbed_viewer(_BLOCK_DIAGRAM, _panel_svg(), title="Tabs")
    page.write_text(f"{body}<script>{_STEPS_JS}</script>", encoding="utf-8")
    done = subprocess.run(
        [
            _CHROME,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--window-size=1600,1200",
            "--virtual-time-budget=10000",
            "--dump-dom",
            page.as_uri(),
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


def test_the_page_opens_on_the_block_diagram(steps: dict) -> None:
    first = steps["initial"]
    assert (first["bdHidden"], first["fpHidden"]) == (False, True)
    assert first["selected"] == ["block-diagram"]
    assert first["hiddenBtnHidden"] is True


def test_the_front_panel_tab_shows_the_panel_and_zooms_it(steps: dict) -> None:
    shown = steps["onPanel"]
    assert (shown["bdHidden"], shown["fpHidden"]) == (True, False)
    assert shown["selected"] == ["front-panel"]
    assert shown["hiddenBtnHidden"] is False
    assert shown["panelWidth"].endswith("px")
    assert steps["panelZoomed"]["zoom"] > shown["zoom"]


def test_each_picture_keeps_its_own_zoom(steps: dict) -> None:
    assert steps["bdZoomed"]["zoom"] > steps["initial"]["zoom"]
    back = steps["backOnDiagram"]
    assert (back["bdHidden"], back["fpHidden"]) == (False, True)
    assert back["zoom"] == steps["bdZoomed"]["zoom"]
    assert steps["backOnPanel"]["zoom"] == steps["panelZoomed"]["zoom"]


def test_a_click_on_a_tab_control_s_tab_shows_that_page(steps: dict) -> None:
    assert steps["pagesBefore"] == ["50:2"]
    assert steps["pagesAfterClick"] == ["50:0"]


def test_the_hidden_button_shows_the_hidden_objects_and_frames_the_extent(
    steps: dict,
) -> None:
    off, on = steps["off"], steps["on"]
    assert (off["pressed"], off["shown"]) == ("false", False)
    assert off["fit"] == off["window"]
    assert (on["pressed"], on["shown"]) == ("true", True)
    assert on["fit"] == off["extent"]
    base = [float(v) for v in off["viewBox"].split()]
    grown = [float(v) for v in on["viewBox"].split()]
    ext = [float(v) for v in off["extent"].split()]
    assert grown[0] + grown[2] >= ext[2] and grown[1] + grown[3] >= ext[3]
    assert grown[2] > base[2] or grown[3] > base[3]
    # the extent fills the stage on its tighter side and fits on the other
    assert on["fitW"] <= on["stageW"] + 1 and on["fitH"] <= on["stageH"] + 1
    assert max(on["fitW"] / on["stageW"], on["fitH"] / on["stageH"]) > 0.95


def test_the_button_off_again_restores_the_drawn_size(steps: dict) -> None:
    again = steps["offAgain"]
    assert (again["pressed"], again["shown"]) == ("false", False)
    assert again["viewBox"] == steps["off"]["viewBox"]
    assert again["fit"] == steps["off"]["window"]


# ── The combined SVG ─────────────────────────────────────────────────────────

_COMBINED_STEPS_JS = """
(function(){
  const root=document.querySelector('svg[id^="lv-view-"]');
  const tab=n=>root.querySelector('[data-lv-view-tab="'+n+'"]');
  const click=el=>el.dispatchEvent(new MouseEvent('click',{bubbles:true}));
  const panel=root.querySelector('svg[data-lv-view="front-panel"]');
  const state=()=>({root:root.getAttribute('viewBox'),
    panel:panel.getAttribute('viewBox'), fit:panel.getAttribute('data-lv-fit'),
    window:panel.getAttribute('data-lv-window'),
    extent:panel.getAttribute('data-lv-extent'),
    shown:panel.classList.contains('lv-show-hidden'),
    toggle:tab('hidden-objects').style.display,
    pressed:tab('hidden-objects').getAttribute('class')});
  const out={onDiagram:state()};
  click(tab('front-panel')); out.panelOff=state();
  click(tab('hidden-objects')); out.panelOn=state();
  click(tab('block-diagram')); out.backOnDiagram=state();
  click(tab('front-panel')); out.panelAgain=state();
  click(tab('hidden-objects')); out.panelOffAgain=state();
  const pre=document.createElement('pre'); pre.id='lvkit-result';
  pre.textContent=JSON.stringify(out); document.body.appendChild(pre);
})();
"""


@pytest.fixture(scope="module")
def combined_steps(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if _CHROME is None:
        pytest.fail("LVKIT_REQUIRE_CHROME is set but no Chrome was found")
    page = tmp_path_factory.mktemp("combined") / "combined.html"
    svg = render_combined_svg(_BLOCK_DIAGRAM, _panel_svg(), title="Tabs")
    page.write_text(
        f"<html><body>{svg}<script>{_COMBINED_STEPS_JS}</script></body></html>",
        encoding="utf-8",
    )
    done = subprocess.run(
        [
            _CHROME,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--window-size=1600,1200",
            "--virtual-time-budget=10000",
            "--dump-dom",
            page.as_uri(),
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


def _box(viewbox: str) -> list[float]:
    return [float(v) for v in viewbox.split()]


def test_the_combined_svg_shows_hidden_only_with_the_panel(
    combined_steps: dict,
) -> None:
    assert combined_steps["onDiagram"]["toggle"] == "none"
    assert combined_steps["panelOff"]["toggle"] == ""
    assert combined_steps["backOnDiagram"]["toggle"] == "none"


def test_the_combined_svg_toggle_grows_the_panel_to_its_extent(
    combined_steps: dict,
) -> None:
    off, on = combined_steps["panelOff"], combined_steps["panelOn"]
    assert (off["shown"], on["shown"]) == (False, True)
    assert off["fit"] == off["window"] and on["fit"] == off["extent"]
    base, grown, ext = _box(off["panel"]), _box(on["panel"]), _box(off["extent"])
    assert grown[0] <= min(base[0], ext[0]) and grown[1] <= min(base[1], ext[1])
    assert grown[0] + grown[2] >= ext[2] and grown[1] + grown[3] >= ext[3]
    assert grown[2] > base[2] or grown[3] > base[3]
    # the outer viewBox follows the picture shown, plus the tab strip above it
    assert _box(on["root"])[2] == grown[2] and _box(on["root"])[3] == grown[3] + 24


def test_the_combined_svg_toggle_off_restores_the_drawn_panel(
    combined_steps: dict,
) -> None:
    assert (
        combined_steps["panelOffAgain"]["panel"] == combined_steps["panelOff"]["panel"]
    )
    again, off = combined_steps["panelOffAgain"], combined_steps["panelOff"]
    assert again["fit"] == off["window"]
    assert combined_steps["panelAgain"]["shown"] is True
