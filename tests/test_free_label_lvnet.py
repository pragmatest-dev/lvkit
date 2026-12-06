"""A block-diagram free label is a ``free-label#<uid> with (text="...")`` line in lvnet,
and a ``terminal`` node is the read of a control's terminal inside a structure."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import render_lvnet
from tests.structure_diagrams import Views, load, root_diagram

_LABEL = (
    '<SL__arrayElement class="label" uid="30">'
    "<bounds>(10, 10, 30, 90)</bounds>"
    '<textRec><text>"Create TestCase objects"</text></textRec></SL__arrayElement>'
)


def _views(tmp_path: Path) -> Views:
    return load(tmp_path, root_diagram([], [_LABEL], []))


def test_a_free_label_is_a_line_with_its_text(tmp_path: Path) -> None:
    views = _views(tmp_path)
    line = '    free-label#30 with (text="Create TestCase objects")'
    assert views.diagram == line
    assert line in views.terse.split("\n")


def test_a_free_label_round_trips(tmp_path: Path) -> None:
    views = _views(tmp_path)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == views.lvnet


@pytest.mark.parametrize("view", ["lvnet", "terse"])
def test_a_free_label_has_no_terminals(tmp_path: Path, view: str) -> None:
    text = getattr(_views(tmp_path), view)
    assert "free-label#30 with (text=" in text
    assert "free-label#30::" not in text
