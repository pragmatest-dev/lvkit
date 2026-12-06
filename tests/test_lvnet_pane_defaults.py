"""A connector-pane control's saved default (spec §3): one field,
``ConnectorPaneTerminal.default``, holds it, written as ``; default <value>`` and read
back to the same value; a default equal to the type's own default is not written and
the reader restores it from the type; a default the file records none of is None,
written `; default ?`. One tiny diagram per case: its lvnet lines and the model
rebuilt from them, field by field (``assert_lossless``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph.lvnet_front_panel_line import default_clause
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.lvnet_reconstruct_common import parse_pane_default
from lvkit.graph.netlist import build_netlist_from_graph
from lvkit.graph.netlist_models import ConnectorPaneTerminal, NetlistModule
from lvkit.models import LVType, LVTypeKind
from tests.error_diagrams import (
    I32,
    REQUIRED,
    Project,
    Vi,
    project,  # noqa: F401  (the fixture)
)
from tests.lvnet_lossless import assert_lossless
from tests.panel_diagrams import array_type
from tests.test_default_data_controls import _flag_vi
from tests.test_typed_defaults import _cluster, _round_trips

NAME = "Draw.vi"


def _bytes(*values: int) -> str:
    """Stored default bytes as the XML holds them."""
    return "".join(f"&amp;#x{value:02x};" for value in values)


def _pane(module: NetlistModule, label: str) -> ConnectorPaneTerminal:
    return next(t for t in module.connector_pane.terminals if t.name == label)


def _row(text: str, label: str) -> str:
    return " ".join(
        next(ln for ln in text.splitlines() if f"in '{label}'" in ln).split()
    )


def _model(project: Project) -> tuple[NetlistModule, NetlistModule, str]:  # noqa: F811
    views = project.views(NAME)
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    assert_lossless(module, rebuilt, NAME)
    _round_trips(views)
    return module, rebuilt, views.lvnet


def test_a_cluster_controls_saved_default_reads_back_to_the_same_value(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi(NAME)
    cluster = _cluster(vi, [("flag", "Boolean"), ("count", "NumInt32")])
    control = vi.control(
        "glyph",
        cluster,
        REQUIRED,
        ddo_class="stdClust",
        default_data=_bytes(1, 0, 0, 0, 7),
    )
    out = vi.indicator("out", cluster, ddo_class="stdClust")
    vi.wire(control, out)
    project.add(vi)
    module, rebuilt, text = _model(project)
    assert "; default Cluster('flag'=True, 'count'=7)" in _row(text, "glyph")
    assert _pane(module, "glyph").default == {"flag": "True", "count": "7"}
    assert _pane(rebuilt, "glyph").default == _pane(module, "glyph").default


def test_an_array_controls_saved_default_reads_back_to_the_same_value(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi(NAME)
    glyphs = vi.control(
        "glyphs",
        array_type(vi, I32),
        REQUIRED,
        ddo_class="stdArray",
        default_data=_bytes(0, 0, 0, 2, 0, 0, 0, 1, 0, 0, 0, 2),
    )
    out = vi.indicator("out", array_type(vi, I32), ddo_class="stdArray")
    vi.wire(glyphs, out)
    project.add(vi)
    module, rebuilt, text = _model(project)
    assert "; default [1, 2]" in _row(text, "glyphs")
    assert _pane(module, "glyphs").default == ["1", "2"]
    assert _pane(rebuilt, "glyphs").default == ["1", "2"]


@pytest.mark.parametrize(
    ("kind", "saved"),
    [
        ("cluster", _bytes(0, 0, 0, 0, 0)),
        ("array", _bytes(0, 0, 0, 0)),
        ("scalar", _bytes(0, 0, 0, 0)),
    ],
)
def test_a_saved_default_equal_to_the_types_default_is_not_written_and_is_restored(
    project: Project,  # noqa: F811
    kind: str,
    saved: str,
) -> None:
    vi = Vi(NAME)
    if kind == "cluster":
        type_id, ddo_class = (
            _cluster(vi, [("flag", "Boolean"), ("n", "NumInt32")]),
            "stdClust",
        )
    elif kind == "array":
        type_id, ddo_class = array_type(vi, I32), "stdArray"
    else:
        type_id, ddo_class = I32, "stdNum"
    control = vi.control(
        "data", type_id, REQUIRED, ddo_class=ddo_class, default_data=saved
    )
    out = vi.indicator("out", type_id, ddo_class=ddo_class)
    vi.wire(control, out)
    project.add(vi)
    module, rebuilt, text = _model(project)
    assert " default" not in _row(text, "data")
    expected = {"cluster": {"flag": "False", "n": "0"}, "array": [], "scalar": 0}[kind]
    assert _pane(module, "data").default == expected
    assert _pane(rebuilt, "data").default == expected


def test_a_control_that_stores_no_default_is_written_unknown_and_reads_back_as_none(
    tmp_path: Path,
) -> None:
    """A control of a VI saved before LabVIEW 8.6 with no ``tdOffset``: its default is
    not recorded."""
    views = _flag_vi(tmp_path / "old", "", (8, 5))
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    assert_lossless(module, rebuilt, NAME)
    assert _row(views.lvnet, "flag").endswith("; default ?")
    assert _pane(module, "flag").default is None
    assert _pane(rebuilt, "flag").default is None


@pytest.mark.parametrize(
    ("underlying", "shown"), [("Variant", "Variant()"), ("Picture", "None")]
)
def test_an_empty_variant_or_picture_default_is_the_types_own_and_not_written(
    underlying: str, shown: str
) -> None:
    lv_type = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=underlying)
    assert default_clause(shown, lv_type) is None
    assert parse_pane_default(None, lv_type) == shown
