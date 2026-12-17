"""Each wire the diagram draws is tagged with the terminal it ends at, which is
how the diff viewer finds the drawn width of a changed wire."""

from __future__ import annotations

import json
import re
from pathlib import Path

from lvkit.graph import load_vi_by_path
from lvkit.load_mode import LoadMode
from lvkit.models import WireStyle
from lvkit.render import render_vi
from lvkit.render.backend import SvgBackend
from lvkit.render.composite import _draw_wire_nets
from lvkit.render.scene import RenderWireNet
from lvkit.render.style import DEFAULT_THEME
from lvkit.vi_diff import diff_vi_files

DATA = Path(__file__).parent / "corpus" / "issues" / "376"


def _wire_sinks(vi: Path) -> dict[str, float]:
    graph, name = load_vi_by_path(vi, LoadMode.MINIMAL, layout=True)
    svg = render_vi(graph, name, interactive=False)
    assert svg is not None
    return {
        sink: float(width)
        for width, sink in re.findall(
            r'<path [^>]*stroke-width="([\d.]+)"[^>]*data-sink="(\w+)"', svg
        )
    }


def test_the_changed_wire_is_drawn_tagged_with_its_sink_in_both_versions() -> None:
    body = diff_vi_files(
        DATA / "A" / "case.vi", DATA / "B" / "case.vi", fmt="json", warm_index=False
    ).body
    (change,) = json.loads(body)["changes"]
    for side in ("A", "B"):
        sinks = _wire_sinks(DATA / side / "case.vi")
        assert sinks[change["uid"]] == 1.2


def test_a_patterned_class_wire_is_tagged_with_its_sink_and_width() -> None:
    style = WireStyle("#a0a0a0", 6.0, core_width=2.0, fill_pattern=(0xFF, 0x81))
    net = RenderWireNet(
        source=None, style=style, branches=[[(0.0, 10.0), (80.0, 10.0)]], sinks=["77"]
    )
    backend = SvgBackend()
    _draw_wire_nets([net], backend, DEFAULT_THEME)
    tagged = [e for e in backend._elements if 'data-sink="77"' in e]
    assert tagged == [
        '<path d="M0.0,10.0 L80.0,10.0" fill="none" stroke="none" '
        'stroke-width="6.0" stroke-linejoin="miter" data-sink="77"/>'
    ]
