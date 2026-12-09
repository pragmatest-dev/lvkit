"""The ``<section id="front-panel">`` markup shared by the VI and ``.ctl`` pages."""

from __future__ import annotations

from html import escape


def front_panel_section(svg: str | None, note: str | None, after_html: str = "") -> str:
    """The front-panel section: the drawing, else ``note`` (why it is missing),
    then ``after_html``. Empty when there is none of the three."""
    if svg:
        body = f'<div class="diagram-container" style="overflow:auto">{svg}</div>'
    elif note:
        body = f'<div class="diagram-note">{escape(note)}</div>'
    else:
        body = ""
    if not body and not after_html:
        return ""
    return f'<section id="front-panel"><h2>Front Panel</h2>{body}{after_html}</section>'
