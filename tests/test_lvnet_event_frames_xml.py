"""What lvnet and JSON print for an Event Structure's frames and a Case Structure's
selector, from tiny block-diagram XML: each way an event names its source, its
settings, and the round trip of the text (spec §8.2).
"""

from __future__ import annotations

from pathlib import Path

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from tests import structure_xml_cases as cases
from tests.structure_diagrams import (
    EVENT_VALUE_CHANGE,
    Views,
    event_structure,
    frame_diagram,
    front_panel_xml,
    load,
    root_diagram,
)
from tests.test_lvnet_identity import _assert_graph_identity


def _round_trips(views: Views) -> None:
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    _assert_graph_identity(module, rebuilt, "T.vi")
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == views.lvnet


def _sources(tmp_path: Path) -> Views:
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml({10: "stop"}, {}), encoding="utf-8"
    )
    return load(tmp_path, cases.event_sources_xml())


def test_each_event_source_has_its_own_word(tmp_path: Path) -> None:
    views = _sources(tmp_path)
    assert views.diagram == (
        "    event-structure#4000:\n"
        "      case this-application 'Timeout' with (lock-front-panel=False):\n"
        "      case front-panel::'stop' 'Value Change':\n"
        "      case this-vi ?(event-type=0x80000020) with ('regFlags'=0x80000001):\n"
        "      case event-structure#4000::dynamic@0 'User Event':\n"
        "      case pane#999 'Value Change':\n"
        "      case ? 'Value Change':"
    )
    _round_trips(views)


def test_terse_leaves_out_the_regflags_bits_it_does_not_decode(
    tmp_path: Path,
) -> None:
    views = _sources(tmp_path)
    assert "      case this-vi ?(event-type=0x80000020):\n" in views.terse
    assert "regFlags" not in views.terse


def test_json_carries_each_event_as_data(tmp_path: Path) -> None:
    views = _sources(tmp_path)
    frames = views.json["body"][0]["frames"]
    assert [f["value"] for f in frames] == ["0", "1", "2", "3", "4", "5"]
    assert frames[0]["events"] == [
        {
            "source": {"kind": "ApplicationEventSource"},
            "type_code": 1073741825,
            "lock_front_panel": False,
            "reg_flags_other": 0,
        }
    ]
    assert frames[1]["events"][0]["source"] == {
        "kind": "FrontPanelEventSource",
        "name": "stop",
        "terminal_uid": "fp10",
        "front_panel_uid": "10",
    }
    assert frames[2]["events"][0]["reg_flags_other"] == 0x80000000
    assert frames[3]["events"][0]["source"] == {
        "kind": "RegisteredEventSource",
        "row": None,
        "dyn_index": 1,
    }
    assert frames[4]["events"][0]["source"] == {
        "kind": "PaneEventSource",
        "uid": "999",
    }
    assert frames[5]["events"][0]["source"] == {
        "kind": "UnstoredEventSource",
        "code": None,
    }


def test_a_frame_that_handles_no_event_is_a_bare_case(tmp_path: Path) -> None:
    views = load(tmp_path, cases.event_without_events_xml())
    assert views.diagram == (
        "    event-structure#4000:\n"
        "      case this-application 'Timeout':\n"
        "      case:"
    )
    assert "events" not in views.json["body"][0]["frames"][1]
    _round_trips(views)


def test_the_case_selector_is_read_back(tmp_path: Path) -> None:
    views = load(tmp_path, cases.case_xml())
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    selectors = [
        o.selector
        for item in rebuilt.body
        for o in getattr(item, "outputs", [])
        if hasattr(o, "selector")
    ]
    assert selectors
    assert all(selector is not None for selector in selectors)
    assert views.diagram.splitlines()[4] == "      case False:"
    _round_trips(views)
    assert module is not None


_TYPEDEF_FRONT_PANEL = (
    '<SL__rootObject class="oHExt" uid="1"><root class="supC" uid="2">'
    '<ddoList><SL__arrayElement uid="10" /></ddoList>'
    '<paneHierarchy class="pane" uid="3"><zPlaneList>'
    '<SL__arrayElement class="fPDCO" uid="10"><objFlags>0</objFlags>'
    "<typeDesc>TypeID(4)</typeDesc>"
    '<ddo class="typeDef" uid="101"><partsList>'
    '<SL__arrayElement class="label" uid="102"><textRec class="textHair">'
    '<text>"stop"</text></textRec></SL__arrayElement>'
    '<SL__arrayElement class="stdNum" uid="103"><typeDesc>TypeID(4)</typeDesc>'
    "<partsList /></SL__arrayElement>"
    "</partsList></ddo></SL__arrayElement>"
    "</zPlaneList></paneHierarchy></root></SL__rootObject>"
)


def test_an_event_names_a_typedef_control_by_the_control_it_wraps(
    tmp_path: Path,
) -> None:
    (tmp_path / "T_FPHb.xml").write_text(_TYPEDEF_FRONT_PANEL, encoding="utf-8")
    frame = frame_diagram(4101, 4102, [])
    xml = root_diagram(
        [
            event_structure(
                4000, [], [frame], [EVENT_VALUE_CHANGE], sources=[103], kinds=[3]
            )
        ],
        [],
        [],
    )
    views = load(tmp_path, xml)
    assert views.diagram == (
        "    event-structure#4000:\n      case front-panel::'stop' 'Value Change':"
    )
    assert "pane#" not in views.terse
    _round_trips(views)
