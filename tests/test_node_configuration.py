"""The configuration a node stores, read as named fields: what an Input Node is set to,
on tiny Timed Loops."""

# ruff: noqa: F811, F401

from __future__ import annotations

import pytest

from lvkit.graph.models import PrimitiveNode
from lvkit.graph.node_configuration import input_node_settings, node_configuration
from lvkit.graph.timed_structure import timed_owners
from tests.error_diagrams import Project, Vi, project
from tests.timed_codegen_diagrams import (
    F,
    states_by_vi,
    timed_loop,
    timing_state,
    unreadable_state,
)

NAME = "Loop.vi"


def _data_nodes(project: Project) -> dict[str, PrimitiveNode]:
    vi = Vi(NAME)
    timed_loop(vi)
    project.add(vi)
    views = project.views(NAME)
    owners = timed_owners(list(views.graph.iter_nodes(views.vi)))
    nodes = {
        owner.role.title: views.graph.get_graph_node(node_id)
        for node_id, owner in owners.items()
    }
    return {
        title: node for title, node in nodes.items() if isinstance(node, PrimitiveNode)
    }


def test_the_settings_are_the_offered_inputs_and_what_is_not_at_its_default(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = timing_state(
        listed=(F.SOURCE_NAME, F.PERIOD, F.MODE, F.OFFSET, F.ERROR),
        source_name='1 "kHz"',
        source_type="1",
        period=100,
        mode=3,
    )
    states_by_vi(monkeypatch, {NAME: state})
    node = _data_nodes(project)["Input Node"]
    assert input_node_settings(node, {F.PERIOD}) == [
        'Source Name: "1 \\"kHz\\""',
        "Period: wired",
        "Offset: 0",
        "Mode: 3",
        'Source Type: "1"',
    ]


def test_a_node_with_no_stored_state_has_no_configuration(project: Project) -> None:
    node = _data_nodes(project)["Input Node"]
    assert input_node_settings(node, ()) == []
    assert node_configuration(node, None) is None


def test_a_state_that_is_not_read_says_why(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    unreadable_state(monkeypatch, "the state is not read")
    node = _data_nodes(project)["Input Node"]
    assert input_node_settings(node, ()) == ["not read: the state is not read"]
