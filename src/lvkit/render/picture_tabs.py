"""The Block Diagram / Front Panel tab shared by the HTML viewers.

A VI has two pictures, its block diagram and its front panel, and a viewer page
that holds both shows one at a time. This module supplies the header's two tab
buttons, their CSS and the script that wires them; it knows nothing about the
page around it. The page defines ``window.lvShowPicture(name)`` (``name`` is
``"block-diagram"`` or ``"front-panel"``), which shows that picture, and each
picture's container carries the same ``data-lv-picture`` value as its button.

The script attaches its listeners with ``addEventListener`` (no inline ``on*``
attributes): the desktop webview runs only nonced ``<script>`` tags.

The same module supplies the "Show hidden" button of the front-panel picture:
the page that holds a panel wires it (it needs the page's zoom and minimap).
"""

from __future__ import annotations

__all__ = [
    "HIDDEN_OBJECTS_BTN_ID",
    "HIDDEN_OBJECTS_BUTTON",
    "HIDDEN_OBJECTS_BUTTON_SHOWN",
    "PICTURE_BLOCK_DIAGRAM",
    "PICTURE_FRONT_PANEL",
    "PICTURE_TABS_BUTTONS",
    "PICTURE_TABS_CSS",
    "PICTURE_TABS_SCRIPT",
]

PICTURE_BLOCK_DIAGRAM = "block-diagram"
PICTURE_FRONT_PANEL = "front-panel"

PICTURE_TABS_BUTTONS = (
    '<span class="lv-picture-tabs" role="tablist" aria-label="Picture">'
    '<button type="button" role="tab" class="lv-picture-tab" '
    f'data-lv-picture="{PICTURE_BLOCK_DIAGRAM}" aria-selected="true">'
    "Block Diagram</button>"
    '<button type="button" role="tab" class="lv-picture-tab" '
    f'data-lv-picture="{PICTURE_FRONT_PANEL}" aria-selected="false">'
    "Front Panel</button>"
    "</span>"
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
    'title="Show the panel\'s hidden objects"{hidden}>Show hidden</button>'
)

# A page that holds a panel along with a diagram starts it ``hidden`` and shows it
# while the Front Panel tab is shown; a page of a panel alone shows it always.
HIDDEN_OBJECTS_BUTTON = _HIDDEN_OBJECTS_BUTTON.replace("{hidden}", " hidden")
HIDDEN_OBJECTS_BUTTON_SHOWN = _HIDDEN_OBJECTS_BUTTON.replace("{hidden}", "")
