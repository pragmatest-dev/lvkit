"""The configuration an Input Node stores and the lines its hover box shows for it, on
tiny Timed Loops."""

# ruff: noqa: F811, F401

from __future__ import annotations

import pytest

from lvkit.graph.models import PrimitiveNode
from lvkit.graph.node_configuration import node_configuration
from lvkit.graph.timed_structure import TimedOwner, timed_owners, timing_field_of
from lvkit.render.input_node import input_node_lines
from tests.error_diagrams import Project, Vi, project
from tests.timed_codegen_diagrams import (
    I32,
    F,
    shown,
    states_by_vi,
    timed_loop,
    timing_state,
    unreadable_state,
)

NAME = "Loop.vi"


def _data_nodes(project: Project) -> dict[str, tuple[PrimitiveNode, TimedOwner]]:
    """Each data node of a Timed Loop whose Input Node shows Period, by its title, with
    the loop it belongs to."""
    vi = Vi(NAME)
    timed_loop(vi, input=[shown(F.PERIOD, I32)])
    project.add(vi)
    views = project.views(NAME)
    nodes = {}
    for node_id, owner in timed_owners(list(views.graph.iter_nodes(views.vi))).items():
        node = views.graph.get_graph_node(node_id)
        assert isinstance(node, PrimitiveNode)
        nodes[owner.role.title] = (node, owner)
    return nodes


def _lines(project: Project, *wired: F) -> tuple[str, ...]:
    """The hover lines of the Input Node with the inputs ``wired`` wired."""
    node, owner = _data_nodes(project)["Input Node"]
    ids = {t.id for t in node.terminals if timing_field_of(t) in wired}
    assert len(ids) == len(wired)
    return input_node_lines(node_configuration(node, owner, ids))


@pytest.mark.parametrize(
    ("wired", "period"), [((), "Period: 100"), ((F.PERIOD,), "Period: wired")]
)
def test_the_settings_are_the_offered_inputs_and_what_is_not_at_its_default(
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
    wired: tuple[F, ...],
    period: str,
) -> None:
    state = timing_state(
        listed=(F.SOURCE_NAME, F.PERIOD, F.MODE, F.OFFSET, F.ERROR),
        source_name='1 "kHz"',
        source_type="1",
        period=100,
        mode=3,
    )
    states_by_vi(monkeypatch, {NAME: state})
    rest = ("Offset: 0", "Mode: 3", 'Source Type: "1"')
    assert _lines(project, *wired) == ('Source Name: "1 \\"kHz\\""', period, *rest)


def test_a_setting_beside_the_timing_cluster_is_listed_when_it_is_set(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    states_by_vi(monkeypatch, {NAME: timing_state(target_data="FPGA_EnableRemoval")})
    assert _lines(project) == ('Target Specific Data: "FPGA_EnableRemoval"',)


def test_a_node_with_no_stored_state_has_no_configuration(project: Project) -> None:
    node, owner = _data_nodes(project)["Input Node"]
    assert node_configuration(node, None, ()) is None
    assert node_configuration(node, owner, ()) is None
    assert input_node_lines(None) == ()


def test_only_the_input_node_has_a_configuration(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    states_by_vi(monkeypatch, {NAME: timing_state(period=100)})
    stored = {
        title: node_configuration(node, owner, ()) is not None
        for title, (node, owner) in _data_nodes(project).items()
    }
    assert stored == {
        "Input Node": True,
        "Left Data Node": False,
        "Right Data Node": False,
        "Output Node": False,
    }


def test_a_state_that_is_not_read_says_why(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    unreadable_state(monkeypatch, "its type is not known")
    assert _lines(project) == ("settings not read: its type is not known",)
