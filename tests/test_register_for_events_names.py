"""Register For Events names its terminals with NI's labels in every view: the
event registration refnum, error in and out, and one ``event source`` for each
registered event (#273). The reader accepts the lvnet back."""

from __future__ import annotations

import json

import pytest

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import render_lvnet
from lvkit.graph.netlist_build import build_netlist_from_graph
from tests.error_diagrams import BOOL, Project, Vi, project  # noqa: F401
from tests.event_diagrams import registration_of
from tests.samples import SAMPLES_ROOT
from tests.user_event_diagrams import register_node, user_event_of

_ROWS = [
    "in 'event registration refnum'",
    "in 'error in (no error)'",
    "in 'event source (set 1)'",
    "in 'event source (set 2)'",
    "out 'event registration refnum'",
    "out 'error out'",
]


def _vi(rows: int) -> Vi:
    vi = Vi("Reg.vi")
    event = user_event_of(vi, "Stop", BOOL)
    registration = registration_of(vi, [(event, 1000)] * rows)
    register_node(vi, registration, [event] * rows)
    return vi


def test_every_terminal_carries_ni_s_label(project: Project) -> None:  # noqa: F811
    project.add(_vi(2))
    views = project.views("Reg.vi")
    text = " ".join(views.diagram.split())
    for row in _ROWS:
        assert " ".join(row.split()) in text
    assert " in 0 " not in f" {text} "
    assert "event source (set 1)" in views.terse
    names = [
        t["name"] for t in json.loads(json.dumps(views.json))["components"][0]["inputs"]
    ]
    assert names[:2] == ["event registration refnum", "error in (no error)"]
    assert names[2:] == ["event source (set 1)", "event source (set 2)"]


def test_one_event_source_is_not_numbered(project: Project) -> None:  # noqa: F811
    project.add(_vi(1))
    views = project.views("Reg.vi")
    assert "in 'event source'" in views.diagram
    assert "(set 1)" not in views.diagram


def test_the_names_round_trip_through_lvnet(project: Project) -> None:  # noqa: F811
    project.add(_vi(2))
    views = project.views("Reg.vi")
    for verbose, text in ((True, views.lvnet), (False, views.terse)):
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name="Reg.vi", verbose=verbose) == text


def test_wires_from_the_named_terminals_round_trip(project: Project) -> None:  # noqa: F811
    from tests.test_user_event_codegen import lifecycle_vi

    project.add(lifecycle_vi())
    views = project.views("Stopper.vi")
    assert "= 'Reg Events'#128::'event registration refnum'" in views.lvnet
    assert "= 'Reg Events'#128::'error out'" in views.lvnet
    for verbose, text in ((True, views.lvnet), (False, views.terse)):
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name="Stopper.vi", verbose=verbose) == text


@pytest.mark.needs_samples
def test_corpus_register_for_events_is_named() -> None:
    from lvkit.graph.describe import describe_vi
    from tests.corpus_graphs import load_corpus_vi

    path = SAMPLES_ROOT.joinpath(
        "DCAF-DAQModule/source/editor node/Register For Events.vi"
    )
    if not path.exists():
        pytest.skip(f"Sample not available: {path}")
    graph, key = load_corpus_vi(path)
    module = build_netlist_from_graph(graph, key)
    text = render_lvnet(module, display_name=path.name, verbose=True)
    assert "in 'event registration refnum'" in text
    assert "in 'event source (set 5)'" in text
    assert "in @2 " not in text
    assert describe_vi(graph, key)
