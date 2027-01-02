"""One SVG holding a VI's block diagram and its front panel, with a tab to swap.

``render_combined_svg`` nests the two pictures' SVGs in one outer ``<svg>``; each
sits at its own viewBox origin, so nothing shifts. The markup is the block
diagram alone (the panel is ``display:none`` and there is no tab strip), so a
viewer that runs no script (an ``<img>``, a documentation page) shows the block
diagram. One inline script draws the two-tab strip above the shown picture and,
on a click, shows the other picture and sets the outer ``viewBox``, ``width`` and
``height`` to it plus the strip. While the front panel is shown the strip also
holds the Show hidden toggle, which is ``picture_tabs.HIDDEN_OBJECTS_JS`` (the
script the viewer pages call) applied to the panel, after which the outer
``viewBox`` follows the panel's.

The script is added the way the diagram's own scripts are (``backend.py``'s
``render``): inside a comment-guarded CDATA section, with the root id in place of
``__ROOT_ID__`` and a guard against running twice.
"""

from __future__ import annotations

import hashlib
import json
import re
from xml.sax.saxutils import quoteattr

from ..render_view import Picture
from .picture_tabs import HIDDEN_OBJECTS_JS, HIDDEN_OBJECTS_LABEL, PICTURE_LABELS

__all__ = ["render_combined_svg"]

_ROOT_TAG_RE = re.compile(r"<svg\b([^>]*)>")
_ATTR_RE = re.compile(r"""([\w:-]+)=("[^"]*"|'[^']*')""")
# Attributes of the block diagram's root the page chrome reads; the outer
# ``<svg>`` carries them so a host that reads the file sees them as before.
_CARRIED = ("data-lv-properties", "data-lv-health")

# The strip's colours are the pictures' own theme variables (the fallbacks are the
# light theme's values), so it follows light and dark with them.
_TAB_CSS = (
    ".lv-view-tab rect{fill:var(--lv-case-bar-fill,#ffffff);"
    "stroke:var(--lv-struct-border,#1e1e1e)}"
    ".lv-view-tab text{fill:var(--lv-text,#1a1a1a)}"
    ".lv-view-tab.lv-on rect{fill:var(--lv-loop-term,#1f3fbf)}"
    ".lv-view-tab.lv-on text{fill:var(--lv-canvas,#ffffff)}"
)

_PICTURE_LABELS_JSON = json.dumps(
    {picture.value: label for picture, label in PICTURE_LABELS.items()}
)

_SWAP_JS = """(function() {
  var root = document.getElementById(__ROOT_ID__);
  if (!root || root.__lvInit) return;
  root.__lvInit = true;
  var NS = "http://www.w3.org/2000/svg", STRIP = 24, TAB = 110;
  var PANEL = "__PANEL__", HIDDEN = {on: false};
  var views = [], kids = root.childNodes;
  for (var i = 0; i < kids.length; i++)
    if (kids[i].getAttribute && kids[i].getAttribute("data-lv-view"))
      views.push(kids[i]);
  var strip = document.createElementNS(NS, "g");
  strip.setAttribute("class", "lv-view-tabs");
  var tabs = {};
  function show(name) {
    var shown = null;
    for (var i = 0; i < views.length; i++) {
      var on = views[i].getAttribute("data-lv-view") === name;
      views[i].style.display = on ? "" : "none";
      if (on) shown = views[i];
      var t = tabs[views[i].getAttribute("data-lv-view")];
      t.group.setAttribute("class", on ? "lv-view-tab lv-on" : "lv-view-tab");
    }
    var vb = shown.viewBox.baseVal;
    hiddenTab.group.style.display =
      shown.getAttribute("data-lv-view") === PANEL ? "" : "none";
    hiddenTab.group.setAttribute("class",
      HIDDEN.on ? "lv-view-tab lv-on" : "lv-view-tab");
    var box = [vb.x, vb.y - STRIP, vb.width, vb.height + STRIP];
    root.setAttribute("viewBox", box.join(" "));
    root.setAttribute("width", vb.width);
    root.setAttribute("height", vb.height + STRIP);
    for (var n in tabs) place(tabs[n], vb);
    place(hiddenTab, vb);
  }
  function place(tab, vb) {
    tab.rect.setAttribute("x", vb.x + tab.index * TAB);
    tab.rect.setAttribute("y", vb.y - STRIP);
    tab.text.setAttribute("x", vb.x + tab.index * TAB + TAB / 2);
    tab.text.setAttribute("y", vb.y - STRIP / 2 + 4);
  }
  function makeTab(label, index, onClick) {
    var g = document.createElementNS(NS, "g");
    g.setAttribute("class", "lv-view-tab");
    g.style.cursor = "pointer";
    var rect = document.createElementNS(NS, "rect");
    rect.setAttribute("width", TAB); rect.setAttribute("height", STRIP);
    var text = document.createElementNS(NS, "text");
    text.setAttribute("text-anchor", "middle");
    text.setAttribute("font-size", "13");
    text.style.pointerEvents = "none";
    text.textContent = label;
    g.appendChild(rect); g.appendChild(text);
    g.addEventListener("click", onClick);
    strip.appendChild(g);
    return { group: g, rect: rect, text: text, index: index };
  }
  var labels = __LABELS__;
  var current = null;
  for (var i = 0; i < views.length; i++) {
    (function(name, index) {
      var tab = makeTab(labels[name] || name, index, function() {
        current = name; show(name);
      });
      tab.group.setAttribute("data-lv-view-tab", name);
      tabs[name] = tab;
    })(views[i].getAttribute("data-lv-view"), i);
  }
  var hiddenTab = makeTab(__HIDDEN_LABEL__, views.length, function() {
    HIDDEN.on = !HIDDEN.on;
    for (var i = 0; i < views.length; i++)
      if (views[i].getAttribute("data-lv-view") === PANEL)
        window.lvSetHiddenObjects(views[i], HIDDEN.on);
    show(current);
  });
  hiddenTab.group.setAttribute("data-lv-view-tab", "hidden-objects");
  root.appendChild(strip);
  for (var i = 0; i < views.length; i++)
    if (views[i].getAttribute("data-lv-view") === PANEL)
      window.lvSetHiddenObjects(views[i], false);
  current = views[0].getAttribute("data-lv-view");
  show(current);
})();"""


def _root_attrs(svg: str) -> dict[str, str]:
    """The attributes of ``svg``'s root tag, each written as the tag writes it
    (quotes and escapes kept)."""
    match = _ROOT_TAG_RE.search(svg)
    if match is None:
        raise ValueError("not an SVG document")
    return {m.group(1): m.group(2) for m in _ATTR_RE.finditer(match.group(1))}


def _viewbox(attrs: dict[str, str]) -> tuple[float, float, float, float]:
    x, y, w, h = (float(v) for v in attrs["viewBox"][1:-1].split())
    return x, y, w, h


def _nested(svg: str, view: Picture, *, hidden: bool) -> str:
    """``svg`` placed at its own viewBox origin (its ``width`` and ``height`` are
    already its viewBox's size) and tagged as ``view``."""
    x, y, _, _ = _viewbox(_root_attrs(svg))
    style = ' style="display:none"' if hidden else ""
    extra = f' x="{x:g}" y="{y:g}" data-lv-view="{view.value}"{style}'
    return _ROOT_TAG_RE.sub(lambda m: f"<svg{extra}{m.group(1)}>", svg, count=1)


def render_combined_svg(bd_svg: str, fp_svg: str, *, title: str) -> str:
    """One SVG of the block diagram (``bd_svg``) and the front panel (``fp_svg``),
    the block diagram shown, with a Block Diagram / Front Panel tab strip drawn by
    the file's own script."""
    bd = _root_attrs(bd_svg)
    x, y, w, h = _viewbox(bd)
    digest = hashlib.sha256((bd_svg + "\x00" + fp_svg).encode("utf-8")).hexdigest()[:8]
    root_id = f"lv-view-{digest}"
    carried = "".join(f" {k}={bd[k]}" for k in _CARRIED if k in bd)
    head = (
        f'<svg xmlns="http://www.w3.org/2000/svg" id="{root_id}" role="img" '
        f"aria-label={quoteattr(title)}{carried} "
        f'width="{w:.0f}" height="{h:.0f}" viewBox="{x:.0f} {y:.0f} {w:.0f} {h:.0f}">'
    )
    script = (
        _SWAP_JS.replace("__ROOT_ID__", f'"{root_id}"')
        .replace("__PANEL__", Picture.FRONT_PANEL.value)
        .replace("__LABELS__", _PICTURE_LABELS_JSON)
        .replace("__HIDDEN_LABEL__", json.dumps(HIDDEN_OBJECTS_LABEL))
    )
    script = f"{HIDDEN_OBJECTS_JS}\n{script}"
    return "\n".join(
        [
            head,
            f"<style>{_TAB_CSS}</style>",
            _nested(bd_svg, Picture.BLOCK_DIAGRAM, hidden=False),
            _nested(fp_svg, Picture.FRONT_PANEL, hidden=True),
            f"<script>/*<![CDATA[*/\n{script}\n/*]]>*/</script>",
            "</svg>",
        ]
    )
