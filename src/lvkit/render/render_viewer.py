"""Build the single-VI render viewer HTML page.

A PURE builder mirroring :mod:`lvkit.render.diff_viewer`: given ONE already-
rendered SVG, staples it into a self-contained HTML page with a thin toolbar
(title + zoom group + the shared diagram-theme control) and a single scrollable,
zoom/pan pane. No VI loading, no disk reads beyond the packaged template, no
argv — the caller (the CLI's ``render --format html``, a future VSCode
extension) renders the SVG and passes it in.

The embedded SVG is expected to be rendered ``--theme auto`` (so the toolbar's
theme button can re-theme it live via ``document.documentElement``'s
``data-theme``) and interactive (it keeps its own frame-toggle/hover JS + root
id; this viewer only rescales + pans it).
"""

from __future__ import annotations

from html import escape
from importlib.resources import files

from ..render_view import Picture
from .connector_pane_panel import (
    CONNECTOR_PANE_BUTTON,
    CONNECTOR_PANE_CSS,
    CONNECTOR_PANE_SCRIPT,
)
from .help_tip import HELP_TIP
from .picture_tabs import (
    HIDDEN_OBJECTS_BUTTON,
    HIDDEN_OBJECTS_BUTTON_SHOWN,
    HIDDEN_OBJECTS_SCRIPT,
    PICTURE_TABS_BUTTONS,
    PICTURE_TABS_CSS,
    PICTURE_TABS_SCRIPT,
)
from .properties_panel import PROPERTIES_BUTTON, PROPERTIES_PANEL
from .theme_control import THEME_CONTROL_BUTTON, THEME_CONTROL_SCRIPT

__all__ = ["build_ctl_viewer", "build_render_viewer", "build_tabbed_viewer"]


def _viewer_page(
    svg: str,
    title: str,
    *,
    properties_button: str,
    properties_panel: str,
    connector_button: str,
    connector_script: str,
    connector_css: str,
    tabs_button: str = "",
    tabs_css: str = "",
    tabs_script: str = "",
    hidden_button: str = "",
) -> str:
    template = (files("lvkit.render") / "templates" / "render_viewer.html").read_text(
        encoding="utf-8"
    )
    html = (
        template.replace("__TITLE__", escape(title))
        .replace("__THEME_BTN__", THEME_CONTROL_BUTTON)
        .replace("__THEME_SCRIPT__", THEME_CONTROL_SCRIPT)
        .replace("__PROPERTIES_BTN__", properties_button)
        .replace("__PROPERTIES_PANEL__", properties_panel)
        .replace("__CONNECTOR_PANE_BTN__", connector_button)
        .replace("__CONNECTOR_PANE_SCRIPT__", connector_script)
        .replace("__CONNECTOR_PANE_CSS__", connector_css)
        .replace("__HELP_TIP__", HELP_TIP)
        .replace("__PICTURE_TABS__", tabs_button)
        .replace("__PICTURE_TABS_CSS__", tabs_css)
        .replace("__PICTURE_TABS_SCRIPT__", tabs_script)
        .replace("__HIDDEN_BTN__", hidden_button)
        .replace(
            "__HIDDEN_OBJECTS_SCRIPT__", HIDDEN_OBJECTS_SCRIPT if hidden_button else ""
        )
        .replace("__SVG__", svg)
    )
    return "<!doctype html>\n<meta charset='utf-8'>\n" + html


def build_render_viewer(svg: str, *, title: str) -> str:
    """Render the single-pane render viewer page for one VI.

    ``svg`` is the inline block-diagram SVG (rendered ``theme_mode="auto"``).
    ``title`` (plain text) labels the toolbar. Returns the full HTML document as a
    string,
    prefixed with a doctype + charset meta tag so it's a valid standalone file
    AND so an extension's charset-anchored CSP injection matches (same prefix
    contract as :func:`lvkit.render.diff_viewer.build_diff_viewer`).
    """
    return _viewer_page(
        svg,
        title,
        properties_button=PROPERTIES_BUTTON,
        properties_panel=PROPERTIES_PANEL,
        connector_button=CONNECTOR_PANE_BUTTON,
        connector_script=CONNECTOR_PANE_SCRIPT,
        connector_css=CONNECTOR_PANE_CSS,
    )


def build_ctl_viewer(svg: str, *, title: str) -> str:
    """The same zoom/pan viewer page for a ``.ctl`` control's front panel: title,
    zoom, the hidden-objects toggle and the theme toggle, without the VI-only
    Properties and connector-pane panels (a control has neither)."""
    return _viewer_page(
        svg,
        title,
        properties_button="",
        properties_panel="",
        connector_button="",
        connector_script="",
        connector_css="",
        hidden_button=HIDDEN_OBJECTS_BUTTON_SHOWN,
    )


def build_tabbed_viewer(bd_svg: str, fp_svg: str, *, title: str) -> str:
    """The viewer page for a VI's two pictures: its block diagram (shown first)
    and its front panel (``fp_svg``), switched by the Block Diagram / Front Panel
    tab in the header. The Properties and connector-pane buttons belong to the
    Block Diagram; the hidden-objects button to the Front Panel. Same document
    contract as :func:`build_render_viewer`."""
    pictures = (
        f'<div class="lv-picture" data-lv-picture="{Picture.BLOCK_DIAGRAM.value}">'
        f"{bd_svg}</div>"
        f'<div class="lv-picture" data-lv-picture="{Picture.FRONT_PANEL.value}" hidden>'
        f"{fp_svg}</div>"
    )
    return _viewer_page(
        pictures,
        title,
        properties_button=PROPERTIES_BUTTON,
        properties_panel=PROPERTIES_PANEL,
        connector_button=CONNECTOR_PANE_BUTTON,
        connector_script=CONNECTOR_PANE_SCRIPT,
        connector_css=CONNECTOR_PANE_CSS,
        tabs_button=PICTURE_TABS_BUTTONS,
        tabs_css=PICTURE_TABS_CSS,
        tabs_script=PICTURE_TABS_SCRIPT,
        hidden_button=HIDDEN_OBJECTS_BUTTON,
    )
