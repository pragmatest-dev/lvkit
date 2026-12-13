"""A Timed Loop and a Timed Sequence with their four data nodes, in every text view:
describe, lvnet (terse and verbose), JSON, and the lvnet round trip."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lvkit.graph import load_vi_by_path
from lvkit.graph.describe import describe_vi
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_json import netlist_to_dict
from lvkit.load_mode import LoadMode
from lvkit.run_report import ProblemKind, ProblemStage
from tests.lvnet_lossless import assert_lossless
from tests.samples import SAMPLES_ROOT
from tests.timed_diagrams import (
    INPUT,
    LOOP,
    OUTPUT,
    SEQUENCE,
    data_node,
    diagram,
    interior_diagram,
    load,
    timed_loop,
    timed_sequence,
)

_LOOP_VERBOSE = """\
    timed-loop#600 with (stop=if-true):
      in timing : ? with (hidden=True)
      in condition : Boolean
      out i : I32
      function 'XDataNode'#700 with (role=left-data, object=timed-loop#600)
      function 'XDataNode'#710 with (role=right-data, object=timed-loop#600)
      function 'Random Number (0-1)'#720 with (primitive-id=1070):
        out 'number: 0 to 1'@0 : ?
      timed-loop#600::condition unwired
    function 'XDataNode'#800 with (role=input, object=timed-loop#600)
    function 'XDataNode'#810 with (role=output, object=timed-loop#600)"""


def _views(tmp_path: Path, xml: str):  # noqa: ANN202
    graph, vi = load(tmp_path, xml)
    module = build_netlist_from_graph(graph, vi)
    return graph, vi, module


def _loop_xml(**kwargs: object) -> str:
    return diagram(timed_loop(**kwargs), data_node(INPUT), data_node(OUTPUT))  # type: ignore[arg-type]


def test_a_timed_loop_is_read_with_its_four_data_nodes(tmp_path: Path) -> None:
    graph, vi, module = _views(tmp_path, _loop_xml())
    assert graph.problems() == []
    verbose = render_lvnet(module, display_name="T.vi", verbose=True)
    assert verbose.endswith(_LOOP_VERBOSE)
    terse = render_lvnet(module, display_name="T.vi")
    assert "      in timing" not in terse
    assert "    timed-loop#600 with (stop=if-true):\n      in condition" in terse
    assert "role=left-data, object=timed-loop#600)" in terse


def test_describe_names_the_timed_loop_and_its_unwired_stop(tmp_path: Path) -> None:
    graph, vi, _ = _views(tmp_path, _loop_xml())
    text = describe_vi(graph, vi)
    assert "## Control Flow\n  Timed loop\n" in text
    assert "Timed Loop\n  XDataNode\n  XDataNode\n  Random Number" in text
    assert "Tunnels:" not in text


def test_json_has_a_timed_scope_and_four_roles(tmp_path: Path) -> None:
    _, _, module = _views(tmp_path, _loop_xml())
    body = netlist_to_dict(module, verbose=True)["body"]
    scope = next(i for i in body if i.get("uid") == LOOP)
    assert (scope["kind"], scope["scope_kind"]) == ("scope", "timed")
    assert scope["settings"] == {"stop": "if-true"}
    nodes = {
        item["uid"]: item["settings"]
        for item in [*body, *scope["frames"][0]["body"]]
        if item.get("name") == "XDataNode"
    }
    assert {uid: s["role"] for uid, s in nodes.items()} == {
        "700": "left-data",
        "710": "right-data",
        "800": "input",
        "810": "output",
    }
    assert {s["object"] for s in nodes.values()} == {"timed-loop#600"}
    assert nodes["800"]["configuration"] is None


def test_a_timed_loop_round_trips_through_verbose_lvnet(tmp_path: Path) -> None:
    _, _, module = _views(tmp_path, _loop_xml())
    verbose = render_lvnet(module, display_name="T.vi", verbose=True)
    rebuilt = reconstruct_module(parse_lvnet(verbose))
    assert_lossless(module, rebuilt, "T.vi")
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == verbose


def test_two_diagrams_are_a_load_problem(tmp_path: Path) -> None:
    graph, _ = load(tmp_path, _loop_xml(diagrams=2))
    (problem,) = graph.problems()
    assert (problem.stage, problem.kind) == (
        ProblemStage.LOAD,
        ProblemKind.NODE_NOT_READ,
    )
    assert problem.reason == "Timed Loop 600 has 2 frames; lvkit reads only one"


def test_a_data_node_interior_is_not_part_of_the_diagram(tmp_path: Path) -> None:
    xml = diagram(
        timed_loop(interior=interior_diagram()),
        data_node(INPUT, interior_diagram()),
        data_node(OUTPUT),
    )
    graph, vi = load(tmp_path, xml)
    text = describe_vi(graph, vi)
    assert "= 7" not in text
    assert "(unnamed)" not in text


def test_a_timed_sequence_has_one_frame_and_its_two_data_nodes(
    tmp_path: Path,
) -> None:
    xml = diagram(timed_sequence(), data_node("910"), data_node("920"))
    graph, vi, module = _views(tmp_path, xml)
    assert graph.problems() == []
    text = describe_vi(graph, vi)
    assert "## Control Flow\n  Timed sequence (1 frame)\n" in text
    verbose = render_lvnet(module, display_name="T.vi", verbose=True)
    assert "    timed-sequence#900:\n      frame 0:\n" in verbose
    assert (
        "    function 'XDataNode'#910 with (role=input, object=timed-sequence#900)\n"
        in verbose
    )
    assert verbose.endswith(
        "    function 'XDataNode'#920 with (role=output, object=timed-sequence#900)"
    )
    body = netlist_to_dict(module, verbose=True)["body"]
    scope = next(i for i in body if i.get("uid") == SEQUENCE)
    assert scope["scope_kind"] == "sequence"
    rebuilt = reconstruct_module(parse_lvnet(verbose))
    assert_lossless(module, rebuilt, "T.vi")


def test_two_frames_are_a_load_problem(tmp_path: Path) -> None:
    xml = diagram(timed_sequence(2), data_node("910"), data_node("920"))
    graph, _ = load(tmp_path, xml)
    (problem,) = graph.problems()
    assert problem.reason == "Timed Sequence 900 has 2 frames; lvkit reads only one"


_GENERATE_SIGNAL = SAMPLES_ROOT.joinpath(
    "niveristand-engine-simulation-toolkit-fpga-ip",
    "IP Source",
    "Knock Sensor",
    "Generate Signal.vi",
)


@pytest.mark.needs_samples
def test_the_input_node_state_is_one_value_in_describe_lvnet_and_json() -> None:
    graph, vi = load_vi_by_path(_GENERATE_SIGNAL, LoadMode.MINIMAL, layout=False)
    module = build_netlist_from_graph(graph, vi)
    verbose = render_lvnet(module, display_name="G.vi", verbose=True)
    line = next(
        row for row in verbose.splitlines() if "XDataNode'#2047 with (role=input" in row
    )
    configuration = line[line.index("configuration=") + len("configuration=") :]
    configuration = configuration.removesuffix("):")
    assert configuration.startswith("Cluster('Timing'=Cluster('Source Name'=")
    assert "'Period'=1, 'Deadline'=-1, 'Start'=-1, 'Priority'=100" in configuration
    assert f"Input Node: {configuration}" in describe_vi(graph, vi)
    assert (
        "      in 'Source Name'@1 : UserDefinedTagRefnum{'FPGA Clock', "
        "IOName{user-defined, 'FPGA Clock'}, type-name='FPGA Clock'} "
        'unwired ; default "Default FPGA Clock"'
    ) in verbose
    assert "      in timing : TypeDef{" in verbose
    rebuilt = reconstruct_module(parse_lvnet(verbose))
    assert_lossless(module, rebuilt, "G.vi")
    body = netlist_to_dict(module, verbose=True)
    assert json.dumps(configuration)[1:-1] in json.dumps(body)
