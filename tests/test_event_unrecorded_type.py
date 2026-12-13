"""An Event Structure saved before LabVIEW 10 stores no ``EventNodeEvents``: each
frame's registration node holds a front-panel terminal for the control it handles
an event of, and the file records no event type. Every view names the control and
says the type is not recorded; a frame with no such terminal lists no event; a
structure that stores its events is unchanged."""

from __future__ import annotations

import ast
from pathlib import Path

from lvkit.codegen.nodes import generate
from lvkit.codegen.panel_hooks import PanelHooks
from lvkit.graph.models import EventStructureNode
from lvkit.models import EventFrame, FrameEvent
from tests.helpers import make_ctx
from tests.structure_diagrams import (
    EVENT_VALUE_CHANGE,
    Views,
    diag,
    event_structure,
    fp_terminal,
    front_panel_xml,
    load,
    root_diagram,
    srn,
)
from tests.test_lvnet_event_frames_xml import _round_trips

NOT_RECORDED = "<event type not recorded in the file>"
NOT_RECORDED_EVENT = "<event not recorded in the file>"


def _older_xml() -> str:
    """Two frames: one holds a front-panel terminal of control 10 (``ddo`` 101),
    the other holds none (a Timeout)."""
    frames = [
        diag(4101, nodes=[srn(4102, [fp_terminal(4103, 10)])]),
        diag(4201, nodes=[srn(4202, [])]),
    ]
    xml = root_diagram([event_structure(4000, [], frames, [0, 0])], [], [])
    start = xml.index("<EventNodeEvents")
    end = xml.index("</EventNodeEvents>") + len("</EventNodeEvents>")
    return xml[:start] + xml[end:]


def _older(tmp_path: Path) -> Views:
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml({10: "stop"}, {}), encoding="utf-8"
    )
    return load(tmp_path, _older_xml())


def test_lvnet_names_the_control_and_leaves_the_type_unknown(tmp_path: Path) -> None:
    views = _older(tmp_path)
    assert views.diagram == (
        "    event-structure#4000:\n"
        "      case front-panel::'stop' ?:\n"
        "        terminal#4103 with (object=front-panel::'stop')\n"
        "      case ?:"
    )
    _round_trips(views)


def test_json_carries_the_control_and_no_type_code(tmp_path: Path) -> None:
    frames = _older(tmp_path).json["body"][0]["frames"]
    assert frames[0]["events"][0]["source"]["name"] == "stop"
    assert frames[0]["events"][0]["type_code"] is None
    assert frames[1]["events"] == [
        {
            "source": {"kind": "UnstoredEventSource", "code": None},
            "type_code": None,
            "lock_front_panel": True,
            "reg_flags_other": 0,
        }
    ]


def test_describe_names_the_control_and_says_the_type_is_not_recorded(
    tmp_path: Path,
) -> None:
    views = _older(tmp_path)
    assert f'Frame [0] "stop": {NOT_RECORDED}:' in views.describe
    assert f"Frame [1] {NOT_RECORDED_EVENT}:" in views.describe


def test_generate_gap_says_the_vi_was_saved_before_labview_10_for_any_frame() -> None:
    node = EventStructureNode(
        id="es1",
        vi_path="test.vi",
        name="Event Structure",
        frames=[
            EventFrame(
                index=0,
                event_label=f"[0] {NOT_RECORDED_EVENT}",
                events=[FrameEvent()],
            )
        ],
        event_types_recorded=False,
    )
    ctx = make_ctx()
    ctx.panel_hooks = PanelHooks("Value", {}, {}, (), (), event_enum_name="Event")
    source = "\n".join(ast.unparse(s) for s in generate(node, ctx).statements)
    assert "saved before LabVIEW 10" in source
    assert "frame [0] <event not recorded in the file>" in source
    assert "raise NotImplementedError" in source


def test_a_structure_that_stores_its_events_is_unchanged(tmp_path: Path) -> None:
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml({10: "stop"}, {}), encoding="utf-8"
    )
    frames = [diag(4101, nodes=[srn(4102, [fp_terminal(4103, 10)])])]
    xml = root_diagram(
        [
            event_structure(
                4000, [], frames, [EVENT_VALUE_CHANGE], sources=[101], kinds=[3]
            )
        ],
        [],
        [],
    )
    views = load(tmp_path, xml)
    assert "      case front-panel::'stop' 'Value Change':\n" in views.diagram
    assert NOT_RECORDED not in views.describe
