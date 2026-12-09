"""A control or indicator whose terminal sits inside a structure is a line of that
structure's body in lvnet, and its container in JSON (#180).

Each case is a tiny block diagram written as heap XML (``placement_cases.py``): the
parser attributes the front-panel terminal to its structure and frame, the graph
and the netlist are built, and the exact text is asserted -- for every structure
kind, for nesting, for two terminals sharing a label, and for the VI's own diagram,
which gets no new line.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph.lvnet_parse import LvnetParseError, parse_lvnet
from lvkit.graph.lvnet_reconstruct import LvnetReconstructError, reconstruct_module
from lvkit.graph.lvnet_value_write import value_text
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from tests import placement_cases as cases
from tests.structure_diagrams import Views, load
from tests.test_lvnet_identity import _assert_graph_identity


def _views(tmp_path: Path, xml: str, front_panel: str = cases.FRONT_PANEL) -> Views:
    (tmp_path / "T_FPHb.xml").write_text(front_panel, encoding="utf-8")
    return load(tmp_path, xml)


def _placed(views: Views, key: str) -> dict[str, tuple[str, tuple[object, ...]]]:
    """Where JSON holds each placed terminal: ``(structure uid, frame matches)``,
    keyed by its ``name`` or its ``terminal_uid``."""
    found: dict[str, tuple[str, tuple[object, ...]]] = {}

    def walk(items: list[dict]) -> None:
        for item in items:
            for frame in item.get("frames", []):
                for inner in frame["body"]:
                    terminal = inner.get("output", inner)
                    if inner["kind"] in ("indicator-write", "control-read"):
                        matches = tuple(frame.get("matches", []))
                        found[terminal[key]] = (item["uid"], matches)
                walk(frame["body"])

    walk(views.json["body"])
    return found


def _round_trips(views: Views) -> None:
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    _assert_graph_identity(module, rebuilt, "T.vi")
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == views.lvnet


_TWO_FRAMES = (
    "{header}"
    "      {first}:\n"
    "        terminal#5010 with (object=front-panel::'Gain')\n"
    "      {second}:\n"
    "        front-panel::'Rate' with (constant=#1040) = 3\n"
    "    front-panel::'Total' with (constant=#709) = 9"
)


@pytest.mark.parametrize(
    ("kind", "header", "first", "second"),
    [
        (
            "case",
            "    case-structure#600:\n      in selector : Boolean unwired\n",
            "case False",
            "case True",
        ),
        (
            "event",
            "    event-structure#4000:\n",
            "case ? 'Timeout'",
            "case ? 'Value Change'",
        ),
        ("flat", "    flat-sequence#1000:\n", "frame 0", "frame 1"),
        ("stacked", "    stacked-sequence#2000:\n", "frame 0", "frame 1"),
        (
            "disable",
            "    diagram-disable#3000:\n",
            "subdiagram enabled",
            "subdiagram disabled",
        ),
    ],
)
def test_a_terminal_in_a_frame_is_a_line_of_that_frame(
    tmp_path: Path, kind: str, header: str, first: str, second: str
) -> None:
    views = _views(tmp_path, cases.placement_xml(kind))
    expected = _TWO_FRAMES.format(header=header, first=first, second=second)
    assert views.diagram == expected
    _round_trips(views)


@pytest.mark.parametrize(
    ("kind", "header", "tail"),
    [
        (
            "whileLoop",
            "while-loop#400 with (stop=if-true):\n      in condition : Boolean\n"
            "      out i : I32",
            "      while-loop#400::condition unwired\n",
        ),
        ("forLoop", "for-loop#400:\n      in N : I32 unwired\n      out i : I32", ""),
        ("inplace", "in-place-element#5000:", ""),
    ],
)
def test_a_terminal_in_a_single_body_is_a_line_of_that_body(
    tmp_path: Path, kind: str, header: str, tail: str
) -> None:
    views = _views(tmp_path, cases.placement_xml(kind))
    assert views.diagram == (
        f"    {header}\n      terminal#5010 with (object=front-panel::'Gain')\n"
        f"      front-panel::'Rate' with (constant=#1040) = 3\n{tail}"
        "    front-panel::'Total' with (constant=#709) = 9"
    )
    _round_trips(views)


def test_a_terminal_in_a_loop_in_a_frame_is_a_line_of_the_loop(
    tmp_path: Path,
) -> None:
    views = _views(tmp_path, cases.nested_xml())
    assert views.diagram == (
        "    case-structure#600:\n"
        "      in selector : Boolean unwired\n"
        "      case False:\n"
        "        terminal#5010 with (object=front-panel::'Gain')\n"
        "      case True:\n"
        "        while-loop#400 with (stop=if-true):\n"
        "          in condition : Boolean\n"
        "          out i : I32\n"
        "          front-panel::'Rate' with (constant=#1040) = 3\n"
        "          while-loop#400::condition unwired\n"
        "    front-panel::'Total' with (constant=#709) = 9"
    )
    _round_trips(views)


def test_json_holds_each_placed_terminal_in_its_scope(tmp_path: Path) -> None:
    (tmp_path / "case").mkdir()
    views = _views(tmp_path / "case", cases.placement_xml("case"))
    in_false = ("600", (False,))
    in_true = ("600", (True,))
    placed = _placed(views, "name")
    assert placed == {"Rate": in_true, "Gain": in_false}
    assert [(o["name"], o["placed"]) for o in views.json["outputs"]] == [
        ("Rate", True),
        ("Total", False),
    ]


def test_a_loop_body_has_no_frame_in_json(tmp_path: Path) -> None:
    views = _views(tmp_path, cases.placement_xml("whileLoop"))
    assert _placed(views, "name") == {"Rate": ("400", ()), "Gain": ("400", ())}


def test_a_vi_with_no_placed_terminal_prints_what_it_always_did(
    tmp_path: Path,
) -> None:
    views = _views(
        tmp_path,
        cases.case_in_without_terminals(),
    )
    assert views.diagram == (
        "    case-structure#600:\n"
        "      in selector : Boolean unwired\n"
        "      case False:\n"
        "      case True:\n"
        "    front-panel::'Total' with (constant=#709) = 9"
    )
    assert "read" not in views.diagram


# ---------------------------------------------------------------------------
# Two terminals with one label
# ---------------------------------------------------------------------------


def _shared(tmp_path: Path, *, indicators: bool) -> Views:
    return _views(
        tmp_path,
        cases.shared_label_xml(indicators=indicators),
        cases.shared_label_front_panel(indicators=indicators),
    )


def test_two_indicators_with_one_label_keep_their_own_sources(tmp_path: Path) -> None:
    views = _shared(tmp_path, indicators=True)
    assert views.lvnet.split("  front-panel:\n")[1].splitlines()[:3] == [
        "    pattern 4800",
        "    out 'x'#20@0 : I32 ? with (class=Digital, "
        "terminal=#5020)",
        "    out 'x'#30@1 : I32 ? with (class=Digital, "
        "terminal=#5030)",
    ]
    assert views.diagram == (
        "    case-structure#600:\n"
        "      in selector : Boolean unwired\n"
        "      case False:\n"
        "      case True:\n"
        "        front-panel::'x'#20 with (constant=#1040) = 2\n"
        "    front-panel::'x'#30 with (constant=#709) = 1"
    )
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    assert [
        (
            o.terminal_uid,
            o.placed,
            value_text(o.source.value, o.source.lv_type),  # type: ignore[union-attr]
        )
        for o in rebuilt.outputs
    ] == [("5020", True, "2"), ("5030", False, "1")]
    _assert_graph_identity(module, rebuilt, "T.vi")
    assert _placed(views, "terminal_uid") == {"5020": ("600", (True,))}
    assert [(o["name"], o["placed"]) for o in views.json["outputs"]] == [
        ("x", True),
        ("x", False),
    ]


def test_two_controls_with_one_label_say_which_is_read(tmp_path: Path) -> None:
    views = _shared(tmp_path, indicators=False)
    assert views.diagram == (
        "    case-structure#600:\n"
        "      in selector : Boolean unwired\n"
        "      case False:\n"
        "      case True:\n"
        "        terminal#5020 with (object=front-panel::'x'#20)"
    )
    _round_trips(views)
    assert _placed(views, "terminal_uid") == {"5020": ("600", (True,))}
    assert [i["terminal_uid"] for i in views.json["inputs"]] == ["5020", "5030"]


@pytest.mark.parametrize("indicators", [True, False])
def test_terse_text_says_which_of_two_same_label_terminals(
    tmp_path: Path, indicators: bool
) -> None:
    views = _shared(tmp_path, indicators=indicators)
    assert "'x'#20" in views.terse
    assert "'x'#30" in views.terse
    rebuilt = reconstruct_module(parse_lvnet(views.terse))
    direction = "output" if indicators else "input"
    pane = [t for t in rebuilt.connector_pane.terminals if t.direction == direction]
    assert [(t.terminal_uid, t.front_panel_uid) for t in pane] == [
        (None, "20"),
        (None, "30"),
    ]
    if indicators:
        assert [o.front_panel_uid for o in rebuilt.outputs] == ["20", "30"]


def test_an_unshared_label_has_its_identity_only_in_verbose_text(
    tmp_path: Path,
) -> None:
    views = _views(tmp_path, cases.placement_xml("case"))
    assert "#50" not in views.terse.replace("terminal#5010", "")
    assert (
        "out 'Rate'#20@0 : I32 ? "
        "with (class=Digital, terminal=#5020)"
    ) in views.lvnet
    assert "in 'Gain'#10 : I32 with (class=Digital, terminal=#5010" in views.lvnet
    assert "terminal=#5010)" in views.lvnet


def test_a_name_that_ends_like_an_identity_is_quoted(tmp_path: Path) -> None:
    views = _views(
        tmp_path,
        cases.placement_xml("case"),
        cases.FRONT_PANEL.replace('"Rate"', '"Rate (id 7)"'),
    )
    assert "front-panel::'Rate (id 7)' with (constant=#1040) = 3" in views.lvnet
    _round_trips(views)


def test_a_read_of_no_control_is_an_error() -> None:
    text = (
        "vi 'V.vi':\n  block-diagram:\n"
        "    for-loop#1:\n      terminal#7 with (object=front-panel::'Missing')\n"
    )
    with pytest.raises(LvnetReconstructError, match="names no control"):
        reconstruct_module(parse_lvnet(text))


def test_read_on_the_vi_diagram_is_an_error() -> None:
    with pytest.raises(LvnetParseError, match="belongs inside a structure"):
        parse_lvnet(
            "vi 'V.vi':\n  block-diagram:\n    terminal#5010 with (object=front-panel::'Gain')\n"  # noqa: E501
        )


_PANE = "vi 'V.vi':\n  front-panel:\n    in 'Gain' : I32\n    out 'Rate' : I32\n"


def test_a_read_after_an_indicator_drive_is_an_error() -> None:
    text = (
        _PANE
        + "  block-diagram:\n    for-loop#1:\n      front-panel::'Rate' = 3\n"
        + "      terminal#5010 with (object=front-panel::'Gain')\n    front-panel::'Rate' = 1\n"  # noqa: E501
    )
    with pytest.raises(LvnetReconstructError, match="first and its indicator"):
        reconstruct_module(parse_lvnet(text))


def test_a_control_is_read_once_in_a_body() -> None:
    text = (
        _PANE
        + "  block-diagram:\n    for-loop#1:\n"
        + "      terminal#5010 with (object=front-panel::'Gain')\n"
        + "      terminal#5010 with (object=front-panel::'Gain')\n    front-panel::'Rate' = 1\n"  # noqa: E501
    )
    with pytest.raises(LvnetReconstructError, match="appears twice"):
        reconstruct_module(parse_lvnet(text))


def test_a_terminal_in_a_structure_lvnet_does_not_write_is_an_error() -> None:
    from lvkit.graph.netlist_fp_placement import FrontPanelPlacements, PlacementError
    from lvkit.models import FPTerminal

    placements = FrontPanelPlacements()
    placements.add_control(
        FPTerminal(
            id="/some/dir/T_BDHb.xml::5010",
            index=None,
            direction="input",
            name="Gain",
            parent="/some/dir/T_BDHb.xml::600",
            frame="True",
            is_public=False,
        )
    )
    with pytest.raises(PlacementError) as error:
        placements.check_all_claimed()
    assert str(error.value) == (
        "front-panel terminals Gain sit inside structure 600, frame True, "
        "which lvnet does not write"
    )
