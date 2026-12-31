"""The hover box of a Timed Loop's or Timed Sequence's data nodes on the rendered
block diagram: LabVIEW's name for the node, and on the Input Node what it is set to."""

# ruff: noqa: F811, F401

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Callable

import pytest

from lvkit.graph.core import InMemoryVIGraph
from lvkit.graph.loading import LoadMode
from lvkit.render import render_vi
from lvkit.render.backend import SvgBackend
from lvkit.render.scene import RenderNode, build_scene
from tests.error_diagrams import I32, Project, Vi, project
from tests.timed_codegen_diagrams import (
    F,
    Timed,
    shown,
    states_by_vi,
    timed_loop,
    timed_sequence_node,
    timing_state,
)

NAME = "Loop.vi"
_RANDOM_NUMBER = 1070
_LINES = ('Source Name: "1 kHz"', "Period: wired", "Mode: 3", 'Source Type: "1"')


def _state(**timing: str | int):
    values: dict[str, str | int] = {"source_name": "1 kHz", "source_type": "1"}
    values.update(period=100, mode=3)
    values.update(timing)
    return timing_state(listed=(F.SOURCE_NAME, F.PERIOD, F.MODE), **values)


def _add(
    project: Project,
    name: str = NAME,
    build: Callable[..., Timed] = timed_loop,
) -> Timed:
    """A VI holding a timed structure, its Period wired from a control, and a Random
    Number."""
    vi = Vi(name)
    period = vi.control("period in", I32)
    timed = build(vi, input=[shown(F.PERIOD, I32)])
    vi.wire(period, timed.input[int(F.PERIOD)])
    vi.primitive(_RANDOM_NUMBER, [("number", 0, I32, True)])
    project.add(vi)
    return timed


def _load(project: Project, name: str = NAME) -> tuple[InMemoryVIGraph, str]:
    """The VI loaded with geometry. The tiny files record a position for the data
    nodes only, so every other object is given one."""
    graph = InMemoryVIGraph()
    key = graph.load_vi(project.root / name, LoadMode.MINIMAL, layout=True)
    assert key is not None
    layout = graph.get_layout(key)
    assert layout is not None
    vi_node = graph.get_graph_node(key)
    assert vi_node is not None
    for i, node in enumerate([*graph.iter_nodes(key), vi_node]):
        left = 400.0 + 50 * i
        layout.node_bounds.setdefault(
            node.id.rsplit("::", 1)[-1], (left, 10.0, left + 32, 42.0)
        )
        for terminal in node.terminals:
            uid = terminal.id.rsplit("::", 1)[-1]
            layout.node_bounds.setdefault(uid, (10.0, 60.0, 20.0, 70.0))
            layout.terminal_centers.setdefault(uid, (15.0, 65.0))
    return graph, key


def _scene_nodes(graph: InMemoryVIGraph, key: str) -> dict[str, RenderNode]:
    scene = build_scene(graph, key)
    assert scene is not None
    return {node.dom_id: node for node in scene.nodes}


def _svg(graph: InMemoryVIGraph, key: str) -> ET.Element:
    svg = render_vi(graph, key)
    assert svg is not None
    return ET.fromstring(svg)


def _group(svg: ET.Element, cls: str, dom_id: int) -> ET.Element:
    found = [
        g
        for g in svg.iter()
        if g.get("class") == cls and g.get("data-node") == str(dom_id)
    ]
    assert len(found) == 1
    return found[0]


def _texts(group: ET.Element) -> list[ET.Element]:
    return [e for e in group if e.tag.endswith("}text")]


def _section(svg: ET.Element, dom_id: int) -> list[ET.Element]:
    """The rows under the ``Configuration`` caption of a node's hover box."""
    texts = _texts(_group(svg, "lv-help", dom_id))
    words = [t.text for t in texts]
    if "Configuration" not in words:
        return []
    return texts[words.index("Configuration") + 1 :]


def _rows(svg: ET.Element, dom_id: int) -> list[str]:
    return [t.text or "" for t in _section(svg, dom_id)]


def test_each_data_node_is_headed_by_its_name_and_the_input_node_holds_settings(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    timed = _add(project)
    states_by_vi(monkeypatch, {NAME: _state()})
    nodes = _scene_nodes(*_load(project))
    drawn = {role: nodes[str(uid)] for role, uid in timed.nodes.items()}
    assert {role: node.header_label for role, node in drawn.items()} == {
        "input": "Input Node",
        "left-data": "Left Data Node",
        "right-data": "Right Data Node",
        "output": "Output Node",
    }
    assert {role: node.configuration for role, node in drawn.items()} == {
        "input": _LINES,
        "left-data": (),
        "right-data": (),
        "output": (),
    }


def test_a_data_node_with_a_label_keeps_it(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    timed = _add(project)
    states_by_vi(monkeypatch, {NAME: _state()})
    graph, key = _load(project)
    for node in graph.iter_nodes(key):
        if node.id.endswith(f"::{timed.nodes['input']}"):
            node.label = node.name = "my clock"
    drawn = _scene_nodes(graph, key)[str(timed.nodes["input"])]
    assert drawn.header_label is None
    assert drawn.configuration == _LINES
    texts = _texts(_group(_svg(graph, key), "lv-help", timed.nodes["input"]))
    assert texts[0].text == "my clock"


def test_the_hover_box_lists_the_settings(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    timed = _add(project)
    states_by_vi(monkeypatch, {NAME: _state()})
    graph, key = _load(project)
    svg = _svg(graph, key)
    box = _group(svg, "lv-help", timed.nodes["input"])
    words = [t.text for t in _texts(box)]
    assert words[0] == "Input Node"
    assert words[-5:] == ["Configuration", *_LINES]
    ordinary = [
        g
        for g in svg.iter()
        if g.get("class") == "lv-help"
        and any((t.text or "").startswith("Random Number") for t in _texts(g))
    ]
    assert len(ordinary) == 1
    assert "Configuration" not in [t.text for t in _texts(ordinary[0])]


def test_the_plain_tooltip_lists_the_settings(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    timed = _add(project)
    states_by_vi(monkeypatch, {NAME: _state()})
    group = _group(_svg(*_load(project)), "lv-node", timed.nodes["input"])
    title = next(e for e in group if e.tag.endswith("}title")).text or ""
    lines = title.split("\n")
    assert lines[0] == "Input Node"
    start = lines.index("Configuration:")
    assert lines[start : start + 5] == [
        "Configuration:",
        *(f"  {line}" for line in _LINES),
    ]


def test_a_long_setting_wraps_inside_the_box_and_nothing_is_cut(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = "a very long clock name " * 12 + "x" * 150
    timed = _add(project)
    states_by_vi(monkeypatch, {NAME: _state(source_name=name)})
    svg = _svg(*_load(project))
    rows = _section(svg, timed.nodes["input"])
    rect = next(
        e for e in _group(svg, "lv-help", timed.nodes["input"]) if "width" in e.keys()
    )
    width = float(rect.attrib["width"])
    height = float(rect.attrib["height"])
    measure = SvgBackend().measure_text
    for row in rows:
        size = float(row.attrib["font-size"])
        assert float(row.attrib["x"]) + measure(row.text or "", size) <= width
        assert float(row.attrib["y"]) < height
    left = float(rows[0].attrib["x"])
    first_of_next = next(
        i for i, row in enumerate(rows) if (row.text or "").startswith("Period")
    )
    assert first_of_next > 2
    assert all(float(row.attrib["x"]) > left for row in rows[1:first_of_next])
    shown_text = "".join(row.text or "" for row in rows[:first_of_next])
    assert shown_text.replace(" ", "") == f'SourceName:"{name}"'.replace(" ", "")
    assert [row.text for row in rows[first_of_next:]] == list(_LINES[1:])


def test_a_value_with_markup_characters_is_escaped(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    timed = _add(project)
    states_by_vi(monkeypatch, {NAME: _state(source_name='a<b & "c"')})
    graph, key = _load(project)
    svg = render_vi(graph, key)
    assert svg is not None
    assert "a&lt;b &amp; " in svg
    assert _rows(ET.fromstring(svg), timed.nodes["input"])[0] == (
        'Source Name: "a<b & \\"c\\""'
    )


def test_each_version_shows_its_own_settings(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _add(project, "Before.vi")
    after = _add(project, "After.vi")
    states_by_vi(
        monkeypatch,
        {"Before.vi": _state(mode=3), "After.vi": _state(mode=4)},
    )
    old = _rows(_svg(*_load(project, "Before.vi")), before.nodes["input"])
    new = _rows(_svg(*_load(project, "After.vi")), after.nodes["input"])
    assert old[2] == "Mode: 3"
    assert new[2] == "Mode: 4"


def test_a_timed_sequences_input_node_lists_its_settings(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    timed = _add(project, build=timed_sequence_node)
    states_by_vi(monkeypatch, {NAME: _state()})
    graph, key = _load(project)
    assert _scene_nodes(graph, key)[str(timed.nodes["input"])].configuration == _LINES
    assert _rows(_svg(graph, key), timed.nodes["input"]) == list(_LINES)


def test_an_input_node_with_no_stored_state_has_no_section(project: Project) -> None:
    timed = _add(project)
    graph, key = _load(project)
    assert _scene_nodes(graph, key)[str(timed.nodes["input"])].configuration == ()
    svg = _svg(graph, key)
    assert _section(svg, timed.nodes["input"]) == []
    assert "Configuration" not in ET.tostring(svg, encoding="unicode")
