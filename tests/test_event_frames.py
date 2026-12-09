"""An Event Structure frame keeps the events it handles: each one's type code and
the terminal of the control it comes from, through every view."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.models import EventStructureNode
from lvkit.index.build import project_vi_facts
from lvkit.index.sql import run_query
from lvkit.index.store import db_path, save
from lvkit.load_mode import LoadMode
from lvkit.models import FPTerminal
from tests.error_diagrams import Project, json_event_scopes, project  # noqa: F401
from tests.event_diagrams import (
    PANEL_CLOSE,
    TIMEOUT,
    VALUE_CHANGE,
    event_loop_vi,
)
from tests.samples import SAMPLES_ROOT

_SAMPLES = SAMPLES_ROOT


def _frames(project: Project):  # noqa: F811
    project.add(event_loop_vi())
    views = project.views("Events.vi")
    node = next(
        n
        for n in views.graph.iter_nodes(views.vi)
        if isinstance(n, EventStructureNode)
    )
    return views, node


def test_every_frame_lists_its_events_with_type_code_and_source_control(
    project: Project,  # noqa: F811
) -> None:
    views, node = _frames(project)
    timeout, change, close = node.frames
    assert [e.type_code for e in timeout.events] == [TIMEOUT]
    assert [e.source_terminal_id for e in timeout.events] == [None]
    assert [e.type_code for e in change.events] == [VALUE_CHANGE, VALUE_CHANGE]
    sources = [views.graph.get_terminal(e.source_terminal_id) for e in change.events]
    assert all(isinstance(t, FPTerminal) for t in sources)
    assert [t.name for t in sources] == ["Gain", "Offset"]
    assert [e.type_code for e in close.events] == [PANEL_CLOSE]
    assert close.events[0].source_terminal_id is None


def test_index_keeps_each_source_in_one_event_frame(
    project: Project,  # noqa: F811
    tmp_path,
) -> None:
    views, node = _frames(project)
    graph, key = views.graph, views.vi
    source = graph.get_vi_source_path(key)
    assert source is not None
    save(tmp_path, [project_vi_facts(graph, key, source, tmp_path)])
    rows = run_query(
        tmp_path,
        "SELECT structure_uid, frame, event, type_code, event_type, "
        "source_terminal_id, source_object_uid FROM event_source ORDER BY seq",
    ).rows
    assert [(r[0], r[1], r[2], r[3], r[4]) for r in rows] == [
        (node.id, "0", "Timeout", TIMEOUT, "Timeout"),
        (node.id, "1", '"Gain": Value Change', VALUE_CHANGE, "Value Change"),
        (node.id, "1", '"Offset": Value Change', VALUE_CHANGE, "Value Change"),
        (node.id, "2", "Panel Close?", PANEL_CLOSE, "Panel Close?"),
    ]
    assert [graph.get_terminal(r[5]).name for r in rows[1:3]] == ["Gain", "Offset"]
    assert [r[6] for r in rows[1:3]] == [
        e.source_ddo_uid for e in node.frames[1].events
    ]
    assert [r[6] for r in rows[1:3]] == ["1001", "1031"]

    prefix = node.id.rsplit("::", 1)[0]
    inside = run_query(
        tmp_path,
        "SELECT e.event, n.uid FROM event_source AS e JOIN node AS n "
        "ON n.vi_path = e.vi_path AND n.parent_uid = e.structure_uid "
        "AND n.frame = e.frame WHERE n.kind = 'primitive' "
        "ORDER BY e.seq, n.uid",
    ).rows
    assert inside == [
        ["Timeout", f"{prefix}::140"],
        ['"Gain": Value Change', f"{prefix}::143"],
        ['"Offset": Value Change', f"{prefix}::143"],
        ["Panel Close?", f"{prefix}::150"],
        ["Panel Close?", f"{prefix}::153"],
    ]


def test_the_views_show_the_same_frame_labels(project: Project) -> None:  # noqa: F811
    views, node = _frames(project)
    assert [f.event_label for f in node.frames] == [
        "[0] Timeout",
        '[1] "Gain": Value Change, "Offset": Value Change',
        "[2] Panel Close?",
    ]
    for label in (
        "[0] Timeout",
        '[1] "Gain": Value Change, "Offset": Value Change',
        "[2] Panel Close?",
    ):
        assert f"Frame {label}:" in views.describe
    (scope,) = json_event_scopes(views.json["body"])
    assert [len(f["events"]) for f in scope["frames"]] == [1, 2, 1]
    for text in (views.lvnet, views.terse):
        assert "case this-application 'Timeout':" in text
        assert (
            "case front-panel::'Gain' 'Value Change', "
            "front-panel::'Offset' 'Value Change':"
        ) in text
        assert "case this-vi 'Panel Close?':" in text


@pytest.mark.needs_samples
def test_a_value_change_frame_names_the_control_terminal_of_a_real_vi() -> None:
    vi = _SAMPLES / (
        "JKI-VI-Tester/source/User Interfaces/Graphical Test Runner/"
        "Graphical Test Runner Support/VI Tester About.vi"
    )
    if not vi.exists():
        pytest.skip(f"{vi} not present")
    graph = InMemoryVIGraph()
    key = graph.load_vi(str(vi), LoadMode.MINIMAL, layout=False)
    node = next(n for n in graph.iter_nodes(key) if isinstance(n, EventStructureNode))
    events = [(f.event_label, f.events) for f in node.frames]
    named = {
        label: [graph.get_terminal(e.source_terminal_id).name for e in found]
        for label, found in events
        if all(e.source_terminal_id for e in found)
    }
    assert named['[3] "copyrights": Value Change'] == ["copyrights"]
    assert named['[0] "Cancel": Value Change'] == ["Cancel"]
    assert [e.type_code for e in node.frames[2].events] == [PANEL_CLOSE]


def test_event_sources_are_a_table_of_their_own(
    project: Project,  # noqa: F811
    tmp_path,
) -> None:
    views, node = _frames(project)
    graph, key = views.graph, views.vi
    source = graph.get_vi_source_path(key)
    assert source is not None
    save(tmp_path, [project_vi_facts(graph, key, source, tmp_path)])
    with closing(sqlite3.connect(db_path(tmp_path))) as conn:
        node_columns = [row[1] for row in conn.execute("PRAGMA table_info(nodes)")]
    assert "event_sources" not in node_columns
    count = run_query(tmp_path, "SELECT count(*) FROM event_sources").rows
    assert count == [[4]]
    assert sum(len(f.events) for f in node.frames) == 4
