"""What lvnet, describe and JSON print for each structure's border (#179), from
tiny block-diagram XML: the parser reads the heap, the graph is built, and the
exact text is asserted -- including the neighbouring cases the change did not
mean to touch.

The diagrams are in ``structure_xml_cases.py``, built from ``structure_diagrams.py``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.codegen.builder import build_module
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.run_report import ProblemKind, ProblemStage
from tests import structure_xml_cases as cases
from tests.helpers import exec_generated
from tests.structure_diagrams import Views, expression_tree, front_panel_xml, load
from tests.test_lvnet_identity import _assert_graph_identity


def _round_trips(views: Views) -> None:
    """The verbose text reads back to the same graph and the same text."""
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    _assert_graph_identity(module, rebuilt, "T.vi")
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == views.lvnet


_INCREMENT = (
    "    function 'Increment'#810 with (primitive-id=1057):\n"
    "      out 'x+1'@0 : I32\n"
    "      in 'x'@1 : I32 = {net}"
)


# ---------------------------------------------------------------------------
# Case structure
# ---------------------------------------------------------------------------


def test_a_case_selector_is_not_a_structure_input(tmp_path: Path) -> None:
    views = load(tmp_path, cases.case_xml())
    assert views.diagram == (
        "    case-structure#600:\n"
        "      in selector : Boolean with (constant=#703) = True\n"
        "      tunnel in0 : I32 with (constant=#701) = 7\n"
        "      tunnel out0 : I32\n"
        "      case False:\n"
        "        case-structure#600::out0 unwired\n"
        "      case True:\n"
        "        case-structure#600::out0 with (constant=#640) = 1\n"
        + _INCREMENT.format(net="case-structure#600::out0")
    )
    _round_trips(views)


def test_an_unwired_selector_changes_nothing_else(tmp_path: Path) -> None:
    views = load(tmp_path, cases.case_xml(wire_selector=False))
    assert views.diagram.splitlines()[:2] == [
        "    case-structure#600:",
        "      in selector : Boolean unwired",
    ]
    _round_trips(views)


def test_an_input_tunnel_a_frame_reads_has_no_line_of_its_own(tmp_path: Path) -> None:
    views = load(tmp_path, cases.case_xml(read_input=True))
    assert "      tunnel in0 : I32 with (constant=#701) = 7\n" in views.diagram
    assert "      in 'x'@1 : I32 = case-structure#600::in0\n" in views.diagram
    _round_trips(views)


def test_an_unwired_case_output_is_a_default_not_a_constant(tmp_path: Path) -> None:
    views = load(tmp_path, cases.case_xml())
    (merge,) = views.json["body"][0]["outputs"]
    assert [
        (c["position"], c["source"].get("kind", "wire")) for c in merge["cases"]
    ] == [(0, "value"), (1, "wire")]
    assert merge["cases"][0]["source"]["value"] == 0
    in0 = next(
        t
        for t in views.json["body"][0]["terminals"]
        if t["net"]["kind"] == "structure input tunnel" and t["net"]["ordinal"] == 0
    )
    assert in0["source"]["constant"] == "701"
    assert in0["source"]["value"] == 7


def test_describe_keeps_to_the_frames(tmp_path: Path) -> None:
    text = load(tmp_path, cases.case_xml()).describe
    assert "Case Structure (2 frames)" in text
    assert "in0" not in text and "out0" not in text


# ---------------------------------------------------------------------------
# Loops
# ---------------------------------------------------------------------------


def test_a_for_loop_opens_with_its_unread_input_then_its_count(
    tmp_path: Path,
) -> None:
    views = load(tmp_path, cases.loop_xml("forLoop"))
    assert views.diagram == (
        "    for-loop#400:\n"
        "      in N : I32 with (constant=#701) = 5\n"
        "      out i : I32\n"
        "      tunnel in0 : I32 with (constant=#703) = 7"
    )
    terminals = views.json["body"][0]["terminals"]
    assert [(t["net"]["kind"], t["net"]["ordinal"]) for t in terminals] == [
        ("For Loop count terminal", None),
        ("iteration terminal", None),
        ("structure input tunnel", 0),
    ]
    assert terminals[0]["source"]["value"] == 5
    _round_trips(views)


def test_a_while_loop_says_how_its_condition_reads(tmp_path: Path) -> None:
    (tmp_path / "stop").mkdir()
    stop = load(tmp_path / "stop", cases.loop_xml("whileLoop"))
    assert stop.diagram == (
        "    while-loop#400 with (stop=if-true):\n"
        "      in condition : Boolean\n"
        "      out i : I32\n"
        "      tunnel in0 : I32 with (constant=#703) = 7\n"
        "      while-loop#400::condition with (constant=#705) = False"
    )
    _round_trips(stop)
    (tmp_path / "go").mkdir()
    go = load(tmp_path / "go", cases.loop_xml("whileLoop", stop_if_true=False))
    assert go.diagram.splitlines()[0] == "    while-loop#400 with (stop=if-false):"
    assert go.json["body"][0]["settings"] == {"kind": "while", "stop": "if-false"}
    _round_trips(go)


def test_a_while_loop_conditional_terminal_is_found_by_its_class(
    tmp_path: Path,
) -> None:
    stop = load(tmp_path, cases.loop_xml("whileLoop", stop_tag="loopEndDCO"))
    assert stop.diagram == (
        "    while-loop#400 with (stop=if-true):\n"
        "      in condition : Boolean\n"
        "      out i : I32\n"
        "      tunnel in0 : I32 with (constant=#703) = 7\n"
        "      while-loop#400::condition with (constant=#705) = False"
    )


# ---------------------------------------------------------------------------
# Sequences, Disable and Event structures
# ---------------------------------------------------------------------------


def test_a_flat_sequence_drives_a_tunnel_only_in_the_frame_that_wires_it(
    tmp_path: Path,
) -> None:
    views = load(tmp_path, cases.flat_sequence_xml())
    assert views.diagram == (
        "    flat-sequence#1000:\n"
        "      tunnel in0 : I32 with (frame=0, constant=#701) = 7\n"
        "      tunnel out0 : I32 with (frame=1)\n"
        "      frame 0:\n"
        "      frame 1:\n"
        "        flat-sequence#1000::out0 with (constant=#1030) = 3\n"
        + _INCREMENT.format(net="flat-sequence#1000::out0")
    )
    (drive,) = views.json["body"][0]["outputs"]
    assert (drive["kind"], drive["net"]["kind"], drive["net"]["ordinal"]) == (
        "frame-output",
        "frame output tunnel",
        0,
    )
    assert (drive["position"], drive["value"]["constant"], drive["value"]["value"]) == (
        1,
        "1030",
        3,
    )
    _round_trips(views)


def test_a_stacked_sequence_counts_every_input_tunnel_read_or_not(
    tmp_path: Path,
) -> None:
    views = load(tmp_path, cases.stacked_sequence_xml())
    assert views.diagram == (
        "    stacked-sequence#2000:\n"
        "      tunnel in0 : I32 with (constant=#701) = 7\n"
        "      tunnel in1 : I32 with (constant=#703) = 9\n"
        "      tunnel out0 : I32\n"
        "      frame 0:\n"
        "        function 'Increment'#820 with (primitive-id=1057):\n"
        "          out 'x+1'@0 : I32\n"
        "          in 'x'@1 : I32 = stacked-sequence#2000::in0\n"
        "      frame 1:\n"
        "        stacked-sequence#2000::out0 with (constant=#2030) = 3\n"
        + _INCREMENT.format(net="stacked-sequence#2000::out0")
    )
    _round_trips(views)


def test_a_disable_structure_drives_its_output_in_the_frame_that_wires_it(
    tmp_path: Path,
) -> None:
    views = load(tmp_path, cases.disable_xml())
    assert views.diagram == (
        "    diagram-disable#3000:\n"
        "      tunnel in0 : I32 with (constant=#701) = 7\n"
        "      tunnel out0 : I32\n"
        "      subdiagram enabled:\n"
        "        diagram-disable#3000::out0 with (constant=#3030) = 3\n"
        "      subdiagram disabled:\n"
        "        diagram-disable#3000::out0 unwired\n"
        + _INCREMENT.format(net="diagram-disable#3000::out0")
    )
    _round_trips(views)


def test_an_event_structure_has_a_timeout_and_one_dynamic_net(tmp_path: Path) -> None:
    views = load(tmp_path, cases.event_xml())
    assert views.diagram == (
        "    event-structure#4000:\n"
        "      in timeout : I32 with (constant=#701) = -1\n"
        "      in dynamic : I32 with (constant=#703) = 5\n"
        "      tunnel out0 : I32\n"
        "      case ? 'Timeout':\n"
        "        event-structure#4000::out0 unwired\n"
        "      case ? 'Value Change':\n"
        "        event-structure#4000::out0 with (constant=#4050) = 3\n"
        "        event-structure#4000::dynamic with (constant=#4052) = 9\n"
        + _INCREMENT.format(net="event-structure#4000::out0")
        + "\n    function 'Increment'#820 with (primitive-id=1057):\n"
        "      out 'x+1'@0 : I32\n"
        "      in 'x'@1 : I32 = event-structure#4000::dynamic"
    )
    terminals = views.json["body"][0]["terminals"]
    assert [(t["net"]["kind"], t["net"]["ordinal"]) for t in terminals] == [
        ("Event Structure timeout terminal", None),
        ("Event Structure dynamic terminal", None),
        ("frame output tunnel", 0),
    ]
    assert [
        (o["kind"], o["net"]["kind"]) for o in views.json["body"][0]["outputs"]
    ] == [
        ("case-output-tunnel", "frame output tunnel"),
        ("frame-output", "Event Structure dynamic terminal"),
    ]
    _round_trips(views)


def test_a_conditional_disable_label_is_one_string_literal(tmp_path: Path) -> None:
    views = load(tmp_path, cases.conditional_disable_xml())
    assert views.diagram == (
        "    conditional-disable#3000:\n"
        "      tunnel out0 : I32\n"
        '      subdiagram "TARGET==a\\"b" with (active=True):\n'
        "        conditional-disable#3000::out0 with (constant=#3030) = 3\n"
        "      subdiagram default:\n"
        "        conditional-disable#3000::out0 unwired\n"
        + _INCREMENT.format(net="conditional-disable#3000::out0")
    )
    assert [
        (f["condition"], f["is_default"], f["active"])
        for f in views.json["body"][0]["frames"]
    ] == [('TARGET==a"b', False, True), (None, True, False)]
    assert 'Frame "TARGET==a"b" (default):' in views.describe
    assert views.graph.problems() == []
    _round_trips(views)


def test_a_condition_operator_lvkit_cannot_read_shows_and_is_reported(
    tmp_path: Path,
) -> None:
    views = load(tmp_path, cases.conditional_disable_xml(operator="F0"))
    assert views.diagram.startswith(
        "    conditional-disable#3000:\n      tunnel out0 : I32\n"
        '      subdiagram "TARGET ? a\\"b" with (active=True):\n'
    )
    conditions = [f["condition"] for f in views.json["body"][0]["frames"]]
    assert conditions == ['TARGET ? a"b', None]
    assert 'Frame "TARGET ? a"b" (default):' in views.describe
    (problem,) = views.graph.problems()
    assert (problem.stage, problem.kind, problem.reason) == (
        ProblemStage.LOAD,
        ProblemKind.VALUE_NOT_READ,
        "Conditional Disable structure 3000 frame 0: lvkit could not read the "
        "operator of its condition (code 0xF0)",
    )
    _round_trips(views)


# A comparison: ``SYMBOL <code> VALUE`` (strings 0 and 1).
def _comparison(code: str) -> tuple[list[str], str]:
    return ["TARGET", 'a"b'], expression_tree(
        [("FF", "01", "2", code), ("00", "FF", "-1", "00"), ("00", "FF", "-1", "01")]
    )


# The trees of frames 0 and 2 of an outside tester's VI (Conditional Disable
# OR.vi), as its bytes store them.
_TESTER_OR = (
    ["TARGET_TYPE", "Windows", "Mac"],
    expression_tree(
        [
            ("FF", "03", "4", "FB"),
            ("03", "FF", "-1", "00"),
            ("03", "FF", "-1", "01"),
            ("00", "01", "2", "FD"),
            ("00", "05", "6", "FD"),
            ("04", "FF", "-1", "00"),
            ("04", "FF", "-1", "02"),
        ]
    ),
)
_TESTER_AND = (
    ["TARGET_BITNESS", "64", "TARGET_TYPE", "Mac"],
    expression_tree(
        [
            ("FF", "03", "4", "FC"),
            ("03", "FF", "-1", "00"),
            ("03", "FF", "-1", "01"),
            ("00", "01", "2", "FD"),
            ("00", "05", "6", "FE"),
            ("04", "FF", "-1", "02"),
            ("04", "FF", "-1", "03"),
        ]
    ),
)
# (A==1 || B!=2) && C==3: an || inside an &&.
_NESTED = (
    ["A", "1", "B", "2", "C", "3"],
    expression_tree(
        [
            ("FF", "01", "8", "FC"),
            ("00", "02", "5", "FB"),
            ("01", "03", "4", "FD"),
            ("02", "FF", "-1", "00"),
            ("02", "FF", "-1", "01"),
            ("01", "06", "7", "FE"),
            ("05", "FF", "-1", "02"),
            ("05", "FF", "-1", "03"),
            ("00", "09", "10", "FD"),
            ("08", "FF", "-1", "04"),
            ("08", "FF", "-1", "05"),
        ]
    ),
)


@pytest.mark.parametrize(
    ("condition", "label"),
    [
        (_comparison("FD"), 'TARGET==a"b'),
        (_comparison("FE"), 'TARGET!=a"b'),
        (_TESTER_OR, "TARGET_TYPE==Windows || TARGET_TYPE==Mac"),
        (_TESTER_AND, "TARGET_BITNESS==64 && TARGET_TYPE!=Mac"),
        (_NESTED, "(A==1 || B!=2) && C==3"),
    ],
)
def test_a_condition_reads_by_its_tree_in_every_view(
    tmp_path: Path, condition: tuple[list[str], str], label: str
) -> None:
    views = load(tmp_path, cases.conditional_disable_xml(condition=condition))
    escaped = label.replace('"', '\\"')
    assert views.diagram.startswith(
        "    conditional-disable#3000:\n      tunnel out0 : I32\n"
        f'      subdiagram "{escaped}" with (active=True):\n'
    )
    conditions = [f["condition"] for f in views.json["body"][0]["frames"]]
    assert conditions == [label, None]
    assert f'Frame "{label}" (default):' in views.describe
    assert views.graph.problems() == []
    _round_trips(views)
    source = build_module(
        views.graph.get_vi_context(views.vi), views.vi, graph=views.graph
    )
    namespace: dict[str, object] = {}
    exec_generated(source, namespace, "t.py")  # noqa: S102
    assert namespace["t"]() is None


@pytest.mark.parametrize("operator", ["FD", "F0"])
def test_generate_runs_the_enabled_frame_of_a_conditional_disable(
    tmp_path: Path, operator: str
) -> None:
    views = load(tmp_path, cases.conditional_disable_xml(operator=operator))
    source = build_module(
        views.graph.get_vi_context(views.vi), views.vi, graph=views.graph
    )
    namespace: dict[str, object] = {}
    exec_generated(source, namespace, "t.py")  # noqa: S102
    function = namespace["t"]
    assert callable(function)
    assert function() is None


def test_a_type_specialization_drives_its_output_like_the_other_disables(
    tmp_path: Path,
) -> None:
    views = load(tmp_path, cases.conditional_disable_xml(type_specialization=True))
    assert views.diagram == (
        "    type-specialization#3000:\n"
        "      tunnel out0 : I32\n"
        "      subdiagram 0 with (active=True):\n"
        "        type-specialization#3000::out0 with (constant=#3030) = 3\n"
        "      subdiagram 1:\n"
        "        type-specialization#3000::out0 unwired\n"
        + _INCREMENT.format(net="type-specialization#3000::out0")
    )
    _round_trips(views)


def test_an_event_on_a_control_names_the_control(tmp_path: Path) -> None:
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml({10: "stop"}, {}), encoding="utf-8"
    )
    views = load(tmp_path, cases.event_on_control_xml())
    assert views.diagram == (
        "    event-structure#4000:\n"
        "      case this-application 'Timeout':\n"
        "      case front-panel::'stop' 'Value Change':"
    )
    (event,) = views.json["body"][0]["frames"][1]["events"]
    assert (event["source"]["kind"], event["source"]["name"]) == ("control", "stop")
    _round_trips(views)


def test_a_value_handed_from_one_flat_sequence_frame_to_the_next_is_one_net(
    tmp_path: Path,
) -> None:
    (tmp_path / "read").mkdir()
    read = load(tmp_path / "read", cases.flat_sequence_hand_over_xml())
    assert read.diagram == (
        "    flat-sequence#1000:\n"
        "      tunnel in0 : I32 with (frame=1) = flat-sequence#1000::out0\n"
        "      tunnel out0 : I32 with (frame=0)\n"
        "      frame 0:\n"
        "        flat-sequence#1000::out0 with (constant=#1030) = 3\n"
        "      frame 1:\n"
        "        function 'Increment'#820 with (primitive-id=1057):\n"
        "          out 'x+1'@0 : I32\n"
        "          in 'x'@1 : I32 = flat-sequence#1000::in0"
    )
    _round_trips(read)
    (tmp_path / "unread").mkdir()
    unread = load(
        tmp_path / "unread", cases.flat_sequence_hand_over_xml(read_in_frame=False)
    )
    assert unread.diagram == (
        "    flat-sequence#1000:\n"
        "      tunnel in0 : I32 with (frame=1) = flat-sequence#1000::out0\n"
        "      tunnel out0 : I32 with (frame=0)\n"
        "      frame 0:\n"
        "        flat-sequence#1000::out0 with (constant=#1030) = 3\n"
        "      frame 1:"
    )
    _round_trips(unread)
