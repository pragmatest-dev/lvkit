"""``object=[…], rows=[…]`` on the node line of a Bundle / Unbundle By Name, an Event
Data or Event Filter Node and the In Place Element border nodes (spec §7): the
terminals each node's file marks as the object it acts on and as its rows, written
in verbose text only. The positions come from the roles the file stores on the
terminals; the position list is the one ``follows=`` uses."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_positions import positions_text, read_positions
from lvkit.graph.lvnet_quoted import LvnetParseError
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import render_lvnet
from lvkit.graph.netlist_object_rows import object_and_rows
from lvkit.models import Terminal, TerminalDirection
from tests.error_diagrams import (
    BOOL,
    I32,
    Project,
    Vi,
    bundle,
    project,  # noqa: F401  (the fixture)
    unbundle,
)
from tests.lvnet_lossless import assert_lossless
from tests.samples import SAMPLES_ROOT

# ---------------------------------------------------------------------------
# The position list
# ---------------------------------------------------------------------------

_POSITION_CASES = [
    ((0,), "[@0]"),
    ((0, 1), "[@0, @1]"),
    ((1, 2, 3, 4), "[@1..@4]"),
    ((0, 2, 3, 4, 5, 7), "[@0, @2..@5, @7]"),
    ((11, 12), "[@11, @12]"),
    ((12, 11), "[@12, @11]"),
]


@pytest.mark.parametrize(("positions", "text"), _POSITION_CASES)
def test_a_position_list_is_written_and_read_back(
    positions: tuple[int, ...], text: str
) -> None:
    assert positions_text(positions) == text
    assert read_positions(text) == positions


@pytest.mark.parametrize("text", ["@0", "[]", "[@0..]", "[@3..@1]", "[0]", "[@a]"])
def test_text_that_is_not_a_position_list_is_a_grammar_violation(text: str) -> None:
    with pytest.raises(LvnetParseError):
        read_positions(text)


# ---------------------------------------------------------------------------
# From the stored roles
# ---------------------------------------------------------------------------


def _terminal(index: int, role: str | None) -> Terminal:
    return Terminal(
        id=f"t{index}",
        index=index,
        direction=TerminalDirection.INPUT,
        nmux_role=role,
    )


def _roles(*roles: str | None) -> list[Terminal]:
    return [_terminal(i, role) for i, role in enumerate(roles)]


def test_a_node_with_every_terminal_marked_has_the_agg_terminals_as_its_object() -> (
    None
):
    assert object_and_rows(_roles("agg", "list", "list")) == ((0,), (1, 2))
    assert object_and_rows(_roles("agg", "agg", "list")) == ((0, 1), (2,))


def test_a_node_with_one_unmarked_terminal_has_it_as_its_object() -> None:
    assert object_and_rows(_roles(None, "agg", "list", "list")) == ((0,), (1, 2, 3))
    assert object_and_rows(_roles("list", None, "agg")) == ((1,), (0, 2))


def test_a_node_whose_roles_fit_neither_layout_writes_nothing() -> None:
    assert object_and_rows(_roles(None, None, "list")) is None
    assert object_and_rows(_roles("agg", "agg")) is None
    assert object_and_rows(_roles(None)) is None
    assert object_and_rows(_roles("list", "list")) is None


# ---------------------------------------------------------------------------
# Tiny diagrams
# ---------------------------------------------------------------------------

_NAME = "Rows.vi"


def _header(text: str, word: str) -> str:
    (line,) = [
        ln for ln in text.splitlines() if ln.lstrip().startswith(f"function '{word}'")
    ]
    return re.sub(r"#\d+", "#N", line.strip())


def _round_trips(views, name: str) -> None:  # noqa: ANN001
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    assert_lossless(views.module, rebuilt, name)
    assert render_lvnet(rebuilt, display_name=name, verbose=True) == views.lvnet


def test_an_unbundle_by_name_writes_its_cluster_and_its_fields(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi(_NAME)
    node = unbundle(vi, [("status", 0), ("code", 1)])
    vi.wire(vi.error_in(), node["cluster"])
    vi.wire(node["status"], vi.indicator("s", BOOL))
    vi.wire(node["code"], vi.indicator("c", I32))
    project.add(vi)
    views = project.views(_NAME)
    assert _header(views.lvnet, "Unbundle By Name") == (
        "function 'Unbundle By Name'#N with (object=[@0], rows=[@1, @2]):"
    )
    assert "object=" not in views.terse
    assert "rows=" not in views.terse
    _round_trips(views, _NAME)


def test_a_bundle_by_name_writes_both_its_clusters_and_its_fields(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi(_NAME)
    node = bundle(vi, [("status", 0), ("code", 1)])
    vi.wire(vi.error_in(), node["cluster in"])
    vi.wire(vi.bool_constant(True), node["status"])
    vi.wire(vi.int_constant(1), node["code"])
    vi.wire(node["cluster out"], vi.error_out())
    project.add(vi)
    views = project.views(_NAME)
    assert _header(views.lvnet, "Bundle By Name") == (
        "function 'Bundle By Name'#N with (object=[@0, @1], rows=[@2, @3]):"
    )
    assert "object=" not in views.terse
    _round_trips(views, _NAME)


# ---------------------------------------------------------------------------
# Real VIs
# ---------------------------------------------------------------------------

_DCAF = SAMPLES_ROOT / "DCAF-DAQModule/source/editor node/Callback Change Tag.vi"
_DISCOVERY = (
    SAMPLES_ROOT
    / "measurement-plugin-labview/Source/Runtime/Clients/Discovery V1"
    / "Service Location FGV Impl.vi"
)
_JKI_UI = (
    SAMPLES_ROOT
    / "JKI-VI-Tester/source/User Interfaces/Graphical Test Runner"
    / "Graphical Test Runner - Main UI - .vi"
)


def _lvnet(path: Path) -> str:
    from lvkit.graph import load_vi_by_path
    from lvkit.graph.netlist import build_netlist_from_graph
    from lvkit.load_mode import LoadMode

    graph, vi = load_vi_by_path(path, LoadMode.MINIMAL, layout=False)
    module = build_netlist_from_graph(graph, vi)
    text = render_lvnet(module, display_name=path.name, verbose=True)
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert_lossless(module, rebuilt, path.name)
    assert render_lvnet(rebuilt, display_name=path.name, verbose=True) == text
    return text


def _headers(text: str) -> set[str]:
    return {ln.strip() for ln in text.splitlines()}


@pytest.mark.needs_samples
def test_callback_change_tag_writes_the_object_and_rows_of_its_nodes() -> None:
    headers = _headers(_lvnet(_DCAF))
    assert {
        "function 'Unbundle By Name'#414 with (object=[@0], rows=[@1, @2]):",
        "border-node 'Array Index / Replace Elements'#1164 with "
        "(side=read, pair=#1218, object=[@0], rows=[@1, @2]):",
        "border-node 'Unbundle / Bundle Elements'#1132 with "
        "(side=read, pair=#1163, object=[@0], rows=[@1]):",
    } <= headers


@pytest.mark.needs_samples
def test_service_location_fgv_writes_a_map_nodes_object_and_rows() -> None:
    headers = _headers(_lvnet(_DISCOVERY))
    assert (
        "border-node 'Map Get / Replace Value'#1195 with "
        "(side=read, pair=#1241, object=[@0], rows=[@1..@4]):" in headers
    )


@pytest.mark.needs_samples
def test_the_main_ui_writes_an_event_data_nodes_object_and_rows() -> None:
    headers = _headers(_lvnet(_JKI_UI))
    assert "event-data-node#23213 with (object=[@0], rows=[@1..@5]):" in headers
    assert "function 'Bundle By Name'#16809 with (object=[@0, @1], rows=[@2]):" in (
        headers
    )
