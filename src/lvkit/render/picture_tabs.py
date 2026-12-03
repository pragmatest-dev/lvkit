"""The Block Diagram / Front Panel tab shared by the HTML viewers.

A VI has two pictures, its block diagram and its front panel, and a viewer page
that holds both shows one at a time. This module supplies the header's two tab
buttons, their CSS and the script that wires them; it knows nothing about the
page around it. The page defines ``window.lvShowPicture(name)`` (``name`` is
``"block-diagram"`` or ``"front-panel"``), which shows that picture, and each
picture's container carries the same ``data-lv-picture`` value as its button.

The script attaches its listeners with ``addEventListener`` (no inline ``on*``
attributes): the desktop webview runs only nonced ``<script>`` tags.

The same module supplies the "Show hidden" button of the front-panel picture and
the one script (``HIDDEN_OBJECTS_SCRIPT``) that turns it on and off for a panel's
root ``<svg>``: the viewer page, the diff viewer and the combined SVG all call it,
and each wires its button itself (it needs the page's zoom and minimap).
"""

from __future__ import annotations

from ..render_view import Picture

__all__ = [
    "HIDDEN_OBJECTS_BTN_ID",
    "HIDDEN_OBJECTS_BUTTON",
    "HIDDEN_OBJECTS_BUTTON_SHOWN",
    "HIDDEN_OBJECTS_JS",
    "HIDDEN_OBJECTS_LABEL",
    "HIDDEN_OBJECTS_SCRIPT",
    "PICTURE_LABELS",
    "PICTURE_TABS_BUTTONS",
    "PICTURE_TABS_CSS",
    "PICTURE_TABS_SCRIPT",
]

# The words on a picture's tab: the one place they are spelled.
PICTURE_LABELS = {
    Picture.BLOCK_DIAGRAM: "Block Diagram",
    Picture.FRONT_PANEL: "Front Panel",
}
HIDDEN_OBJECTS_LABEL = "Show hidden"


def _tab(picture: Picture, selected: bool) -> str:
    return (
        '<button type="button" role="tab" class="lv-picture-tab" '
        f'data-lv-picture="{picture.value}" '
        f'aria-selected="{"true" if selected else "false"}">'
        f"{PICTURE_LABELS[picture]}</button>"
    )


PICTURE_TABS_BUTTONS = (
    '<span class="lv-picture-tabs" role="tablist" aria-label="Picture">'
    + _tab(Picture.BLOCK_DIAGRAM, True)
    + _tab(Picture.FRONT_PANEL, False)
    + "</span>"
)

PICTURE_TABS_CSS = """
  .lv-picture-tabs{display:inline-flex;gap:0;border:1px solid var(--line);
    border-radius:6px;overflow:hidden}
  .lv-picture-tab{border:0;border-radius:0;background:var(--btn);color:var(--fg)}
  .lv-picture-tab + .lv-picture-tab{border-left:1px solid var(--line)}
  .lv-picture-tab[aria-selected="true"]{background:var(--accent);
    color:var(--accent-fg)}
  .titlebtns[hidden]{display:none}
"""

PICTURE_TABS_SCRIPT = """<script>
(function(){
  var tabs = document.querySelectorAll('.lv-picture-tab');
  function mark(name){
    Array.prototype.forEach.call(tabs, function(t){
      t.setAttribute('aria-selected',
        t.getAttribute('data-lv-picture') === name ? 'true' : 'false');
    });
  }
  // A page that moves between pictures itself (not through a click) calls this
  // to keep the buttons in step.
  window.lvMarkPictureTab = mark;
  Array.prototype.forEach.call(tabs, function(t){
    t.addEventListener('click', function(){
      var name = t.getAttribute('data-lv-picture');
      if (typeof window.lvShowPicture === 'function') window.lvShowPicture(name);
      mark(name);
    });
  });
})();
</script>"""

HIDDEN_OBJECTS_BTN_ID = "lvHiddenBtn"

_HIDDEN_OBJECTS_BUTTON = (
    f'<button id="{HIDDEN_OBJECTS_BTN_ID}" type="button" aria-pressed="false" '
    'title="Show the panel\'s hidden objects"{hidden}>'
    f"{HIDDEN_OBJECTS_LABEL}</button>"
)

# A page that holds a panel along with a diagram starts it ``hidden`` and shows it
# while the Front Panel tab is shown; a page of a panel alone shows it always.
HIDDEN_OBJECTS_BUTTON = _HIDDEN_OBJECTS_BUTTON.replace("{hidden}", " hidden")
HIDDEN_OBJECTS_BUTTON_SHOWN = _HIDDEN_OBJECTS_BUTTON.replace("{hidden}", "")


# The Show hidden toggle of ONE front-panel picture, defined once. A panel's root
# ``<svg>`` carries ``data-lv-extent`` (every object, hidden ones too) and, when the
# panel has a saved window, ``data-lv-window``. Off: the viewBox as drawn and the
# rectangle "fit" frames (``data-lv-fit``) is the window, else the extent. On:
# hidden objects show faded (``lv-show-hidden``), the viewBox grows to take in the
# extent and "fit" frames the extent.
HIDDEN_OBJECTS_JS = """window.lvSetHiddenObjects = function(svg, on) {
  function rect(attr) {
    var v = svg.getAttribute(attr);
    var r = v ? v.split(' ').map(Number) : null;
    return r && r.length === 4 && !r.some(isNaN) ? r : null;
  }
  if (!svg.hasAttribute('data-lv-base-viewbox'))
    svg.setAttribute('data-lv-base-viewbox', svg.getAttribute('viewBox'));
  var base = svg.getAttribute('data-lv-base-viewbox').split(' ').map(Number);
  var ext = rect('data-lv-extent'), win = rect('data-lv-window');
  svg.classList.toggle('lv-show-hidden', on);
  var fit = on ? ext : (win || ext);
  if (fit) svg.setAttribute('data-lv-fit', fit.join(' '));
  else svg.removeAttribute('data-lv-fit');
  if (on && ext) {
    var x1 = Math.min(base[0], ext[0]), y1 = Math.min(base[1], ext[1]);
    var x2 = Math.max(base[0] + base[2], ext[2]);
    var y2 = Math.max(base[1] + base[3], ext[3]);
    svg.setAttribute('viewBox', [x1, y1, x2 - x1, y2 - y1].join(' '));
  } else {
    svg.setAttribute('viewBox', base.join(' '));
  }
};"""

HIDDEN_OBJECTS_SCRIPT = f"<script>\n{HIDDEN_OBJECTS_JS}\n</script>"
