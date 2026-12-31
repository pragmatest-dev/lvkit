"""Build the interactive VI-diff viewer HTML page (roadmap #24).

A PURE builder: given a change-map and two already-rendered SVGs, staples
them into one self-contained HTML page (overlay/before/after/split
modes, global zoom, a numbered change-list sidebar, correlated highlights,
spotlight-on-select, per-pane case-frame control, and deep-linking). No VI
loading, no disk reads beyond the packaged template, no argv — callers (the
CLI's ``diff --format html``, a future VSCode extension, the PR Action) do
all of that and pass in the results.

This module lifts (does not redesign) the prototype at
``.tmp/build_vi_diff_viewer.py``, which loaded VIs, read SVGs off disk, and
wrote its own output file. The HTML/CSS/JS template itself moved verbatim to
``templates/diff_viewer.html`` (see that file's docstring-less header for the
placeholder markers).

VI-Properties/VIHealth/Signature changes are ordinary ``kind="property"``/
``"health"``/``"signature"`` entries inside ``change_map`` now (see
``graph.diff.diff_uid``) -- there is no separate re-derivation here any
more. This module stays a PURE builder: it just serializes whatever
``change_map`` already carries.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import escape
from importlib.resources import files

from ..graph.diff import ChangeMap
from ..render_view import Picture
from .connector_pane_panel import (
    CONNECTOR_PANE_CSS,
    DIFF_CONNECTOR_PANE_BUTTON,
    DIFF_CONNECTOR_PANE_SCRIPT,
)
from .help_tip import HELP_TIP
from .picture_tabs import (
    HIDDEN_OBJECTS_BUTTON_SHOWN,
    HIDDEN_OBJECTS_SCRIPT,
    PICTURE_LABELS,
    PICTURE_TABS_BUTTONS,
    PICTURE_TABS_CSS,
    PICTURE_TABS_SCRIPT,
)
from .properties_panel import DIFF_PROPERTIES_BUTTON, DIFF_PROPERTIES_PANEL
from .script_json import script_json
from .theme_control import THEME_CONTROL_BUTTON, THEME_CONTROL_SCRIPT

__all__ = ["DiffPanels", "build_diff_viewer"]

# The template's markers, e.g. ``__TITLE__``.
_MARKER = re.compile(r"__[A-Z]+(?:_[A-Z]+)*__")


@dataclass(frozen=True)
class DiffPanels:
    """The two versions' front panels (``render_vi_front_panel``, script-less),
    shown on the viewer's Front Panel tab."""

    before_svg: str
    after_svg: str


def build_diff_viewer(
    change_map: ChangeMap,
    before_svg: str,
    after_svg: str,
    *,
    title: str,
    before_label: str,
    after_label: str,
    netlist_rows: list[dict] | None = None,
    panels: DiffPanels | None = None,
    first_picture: Picture = Picture.BLOCK_DIAGRAM,
) -> str:
    """Render the two-pane diff viewer page for one VI pair.

    ``before_svg``/``after_svg`` are expected to be script-less/id-less (i.e.
    rendered via ``render_vi(..., interactive=False)``) — the viewer drives
    its own frame/hover behavior over the ``data-*`` attributes the renderer
    still emits, so there is no id collision to work around (unlike the
    prototype's ``.replace('id="lv-', 'id="before-lv-', 1)`` hack, dropped
    here — increment 1 made it unnecessary).

    ``netlist_rows`` is the JSON form of ``diff.py``'s ``NetlistDiffRow``
    tree (``rows_to_json(netlist_diff_rows(...))`` — see
    ``.tmp/netlist-spec.md`` Phase 3): the SAME rows ``format_diff`` renders
    to text, embedded as ``__NETLIST_TREE__`` so the viewer's Tree view
    renders the identical netlist diff instead of regrouping ``CHANGES``
    client-side. This module stays PURE — it does not build the rows itself
    (that needs loaded graphs); the caller (``cmd_diff``) computes them and
    passes the JSON in. ``None``/omitted renders an empty tree (``[]``).

    ``change_map``'s own ``"changes"`` (``ChangeMap.to_dict()``) already
    includes VI-Properties/VIHealth/Signature changes as ordinary
    ``kind="property"``/``"health"``/``"signature"`` entries (see
    ``graph.diff.diff_uid``) — the Flat list AND the header's "modified"
    tally pick them up for free, with no separate re-derivation from the two
    SVGs' embedded ``data-lv-*`` JSON.

    ``before_svg`` / ``after_svg`` are the first picture of both versions: the
    block diagram, or -- with ``first_picture`` ``"front-panel"`` (a ``.ctl``
    control, which has no block diagram) -- the front panel, shown with no tab.
    ``panels``, for a VI, adds the front panel as a second picture on a Block
    Diagram / Front Panel tab; None gives no tab.

    ``title``, the heading, is HTML; ``before_label`` and ``after_label``, which
    also name the browser tab, are plain text.

    Returns the full HTML document as a string, prefixed with a doctype +
    charset meta tag so it's a valid standalone file.
    """
    data = change_map.to_dict()
    changes = list(data["changes"])
    common = data["common_nodes"]
    added = sum(1 for c in changes if c["change"] == "added")
    removed = sum(1 for c in changes if c["change"] == "removed")
    modified = sum(1 for c in changes if c["change"] == "modified")

    before_label = escape(before_label)
    after_label = escape(after_label)
    page_title = (
        before_label
        if before_label == after_label
        else f"{before_label} → {after_label}"
    )
    control = first_picture is Picture.FRONT_PANEL
    tabbed = panels is not None
    panel_wraps = (
        _panel_wraps(panels, before_label, after_label) if panels is not None else ""
    )

    template = (files("lvkit.render") / "templates" / "diff_viewer.html").read_text(
        encoding="utf-8"
    )

    markers = {
        "__PAGE_TITLE__": page_title,
        "__TITLE__": title,
        "__BEFORE_LABEL__": before_label,
        "__AFTER_LABEL__": after_label,
        "__BEFORE_SVG__": before_svg,
        "__AFTER_SVG__": after_svg,
        "__CHANGES__": script_json(changes),
        "__FRAME_PAIRS__": script_json(data["frame_pairs"]),
        "__NETLIST_TREE__": script_json(netlist_rows or []),
        "__ADD__": str(added),
        "__DEL__": str(removed),
        "__MOD__": str(modified),
        "__COMMON__": str(common),
        "__THEME_BTN__": THEME_CONTROL_BUTTON,
        "__THEME_SCRIPT__": THEME_CONTROL_SCRIPT,
        "__DIFF_PROPERTIES_BTN__": "" if control else DIFF_PROPERTIES_BUTTON,
        "__DIFF_PROPERTIES_PANEL__": "" if control else DIFF_PROPERTIES_PANEL,
        "__DIFF_CONNECTOR_PANE_BTN__": "" if control else DIFF_CONNECTOR_PANE_BUTTON,
        "__DIFF_CONNECTOR_PANE_SCRIPT__": (
            "" if control else DIFF_CONNECTOR_PANE_SCRIPT
        ),
        "__CONNECTOR_PANE_CSS__": CONNECTOR_PANE_CSS,
        "__FIRST_PICTURE__": first_picture.value,
        "__PICTURE_LABELS__": script_json(
            {pic.value: label for pic, label in PICTURE_LABELS.items()}
        ),
        "__PICTURE_TABS__": PICTURE_TABS_BUTTONS if tabbed else "",
        "__PICTURE_TABS_CSS__": PICTURE_TABS_CSS if tabbed else "",
        "__PICTURE_TABS_SCRIPT__": PICTURE_TABS_SCRIPT if tabbed else "",
        "__HIDDEN_BTN__": (HIDDEN_OBJECTS_BUTTON_SHOWN if (tabbed or control) else ""),
        "__HIDDEN_OBJECTS_SCRIPT__": (
            HIDDEN_OBJECTS_SCRIPT if (tabbed or control) else ""
        ),
        "__FP_WRAPS__": panel_wraps,
        "__FP_FRAME_PAIRS__": script_json(data.get("fp_frame_pairs", [])),
        "__HELP_TIP__": HELP_TIP,
    }
    # One pass over the template: a VI's own string that spells a marker stays
    # that string.
    html = _MARKER.sub(lambda m: markers.get(m[0], m[0]), template)
    return "<!doctype html>\n<meta charset='utf-8'>\n" + html


def _panel_wraps(panels: DiffPanels, before_label: str, after_label: str) -> str:
    """The two panes of the Front Panel picture, shown in place of the block
    diagram's when its tab is."""
    return (
        '<div class="pane-wrap wrap-before pic-off" id="beforeWrapFp">'
        f'<span class="pane-label before">BEFORE · {before_label}</span>'
        f'<div class="pane" id="beforePaneFp">{panels.before_svg}</div></div>'
        '<div class="pane-wrap wrap-after pic-off" id="afterWrapFp">'
        f'<span class="pane-label after">AFTER · {after_label}</span>'
        f'<div class="pane" id="afterPaneFp">{panels.after_svg}</div></div>'
    )
