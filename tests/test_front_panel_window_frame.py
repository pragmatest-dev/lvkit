"""The saved window is drawn unmistakably: everything outside it under a light
wash, its edge a dashed outline in the accent colour, the word ``window`` above
its top-left corner; none of it takes a click. A ``.ctl`` has no window, so none
of it is drawn (``render/front_panel/compose.py``)."""

from __future__ import annotations

from lvkit.parser.models import (
    ParsedFPControl,
    ParsedFPPane,
    ParsedFrontPanel,
)
from lvkit.render.front_panel import render_front_panel_svg


def _panel() -> ParsedFrontPanel:
    ctrl = ParsedFPControl(
        uid="5", name="x", control_type="stdNum", bounds=(10, 20, 30, 120)
    )
    return ParsedFrontPanel(
        controls=[ctrl],
        panel_bounds=(0, 0, 100, 200),
        layout=ParsedFPPane(bounds=(0, 0, 100, 200), origin=(0, 0), objects=[ctrl]),
    )


_WINDOW_GROUP = (
    '<g class="lv-window" style="pointer-events:none">\n'
    '<g style="fill-rule:evenodd;fill-opacity:.25">\n'
    '<path d="M-12.0,-12.0 L212.0,-12.0 L212.0,112.0 L-12.0,112.0 L-12.0,-12.0 '
    'L0.0,0.0 L0.0,100.0 L200.0,100.0 L200.0,0.0 L0.0,0.0 L-12.0,-12.0" '
    'fill="#ffffff" stroke="none" stroke-width="0" stroke-linejoin="miter"/>\n'
    "</g>\n"
    '<rect x="0.8" y="0.8" width="198.5" height="98.5" fill="none" '
    'stroke="#9f008e" stroke-width="1.5" stroke-dasharray="6 3"/>\n'
    '<text x="0.0" y="-3.0" font-size="9" text-anchor="start" '
    'fill="#9f008e">window</text>\n'
    "</g>"
)


def test_the_window_is_a_dashed_accent_outline_over_a_wash_of_the_outside() -> None:
    svg = render_front_panel_svg(_panel())
    assert _WINDOW_GROUP in svg
    # drawn after the control, so the wash covers what lies outside the window
    assert svg.index('data-fp-uid="5"') < svg.index('class="lv-window"')


def test_a_control_panel_has_no_window_wash_or_frame() -> None:
    svg = render_front_panel_svg(_panel(), window_frame=False)
    assert "lv-window" not in svg
    assert "stroke-dasharray" not in svg
