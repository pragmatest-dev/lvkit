"""Each wire the diagram draws is tagged with the terminal it ends at, which is
how the diff viewer finds the drawn width of a changed wire."""

from __future__ import annotations

import json
import re
from pathlib import Path

from lvkit.graph import load_vi_by_path
from lvkit.load_mode import LoadMode
from lvkit.render import render_vi
from lvkit.vi_diff import diff_vi_files

DATA = Path(__file__).parent / "data" / "issue376"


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
