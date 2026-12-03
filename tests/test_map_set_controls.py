"""The Map and Set controls (saved classes ``Class0186`` and ``Class0185``): named as
NI names them, with the row display of their inner ``indArr`` part kept, and never
read as an Array control."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.control_classes import display_name, vi_server_class
from lvkit.models import LVType, LVTypeKind
from lvkit.panel.shape import describe
from lvkit.parser.models import ParsedBlockDiagram, ParsedFPControl
from lvkit.parser.vi import _parse_front_panel
from lvkit.pipeline import generate_python
from tests.corpus_graphs import OPENG_USERLIB

_ROW_DISPLAY = (
    '<SL__arrayElement class="indArr" uid="226"><objFlags>0</objFlags>'
    "<partID>8025</partID><bounds>(21, 3, 117, 160)</bounds>"
    "<partsList /><typeDesc>TypeID(2)</typeDesc>"
    '<ddo class="stdNum" uid="229"><objFlags>0</objFlags>'
    "<bounds>(11, -41, 47, -27)</bounds><typeDesc>TypeID(3)</typeDesc></ddo>"
    "<arrayIndices><SL__arrayElement>4</SL__arrayElement></arrayIndices>"
    "</SL__arrayElement>"
)


def _control(cls: str) -> str:
    return (
        f'<ddo class="{cls}" uid="12"><typeDesc>TypeID(1)</typeDesc>'
        "<objFlags>0</objFlags><bounds>(0, 0, 120, 160)</bounds>"
        f"<partsList>{_ROW_DISPLAY}</partsList></ddo>"
    )


def _typedef(cls: str) -> str:
    return (
        '<ddo class="typeDef" uid="11"><objFlags>0</objFlags>'
        f"<bounds>(0, 0, 120, 160)</bounds><partsList>{_control(cls)}</partsList>"
        "</ddo>"
    )


def _panel(tmp_path: Path, control: str) -> ParsedFPControl:
    fp_xml = tmp_path / "Ms_FPHb.xml"
    fp_xml.write_text(
        '<SL__rootObject class="oHExt" uid="1"><root class="supC" uid="2">'
        '<ddoList><SL__arrayElement uid="10" /></ddoList>'
        '<paneHierarchy class="pane" uid="3"><zPlaneList>'
        f'<SL__arrayElement class="fPDCO" uid="10">{control}</SL__arrayElement>'
        "</zPlaneList></paneHierarchy></root></SL__rootObject>",
        encoding="utf-8",
    )
    panel = _parse_front_panel(
        fp_xml, ParsedBlockDiagram(nodes=[], constants=[], wires=[])
    )
    (found,) = panel.controls
    return found


@pytest.mark.parametrize(("cls", "name"), [("Class0186", "Map"), ("Class0185", "Set")])
@pytest.mark.parametrize("wrapped", [False, True])
def test_a_map_or_set_control_is_named_and_keeps_its_row_display(
    tmp_path: Path, cls: str, name: str, wrapped: bool
) -> None:
    control = _panel(tmp_path, _typedef(cls) if wrapped else _control(cls))
    assert control.control_type == cls
    assert display_name(cls) == name
    assert vi_server_class(cls, None) == name
    assert control.starting_properties["index_values"] == [4]
    assert control.element_control_type == "stdNum"
    assert control.element_values == []


@pytest.mark.parametrize(
    ("cls", "reason"),
    [
        ("Class0186", "the panel has no widget for the Map control"),
        ("Class0185", "the panel has no widget for the Set control"),
    ],
)
def test_the_panel_names_a_map_or_set_control_in_its_gap(cls: str, reason: str) -> None:
    lv_type = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Map")
    control = ParsedFPControl(
        uid="m", name="m", control_type=cls, bounds=(0, 0, 20, 100)
    )
    described = describe(control, lv_type, None, "m")
    assert described.kind is None
    assert described.gap == reason


def test_an_array_control_is_unchanged(tmp_path: Path) -> None:
    array = (
        '<ddo class="indArr" uid="12"><typeDesc>TypeID(1)</typeDesc>'
        "<objFlags>0</objFlags><bounds>(0, 0, 40, 100)</bounds>"
        '<partsList /><ddo class="stdNum" uid="13"><objFlags>0</objFlags>'
        "<bounds>(0, 0, 20, 50)</bounds><typeDesc>TypeID(2)</typeDesc></ddo>"
        "<arrayIndices><SL__arrayElement>2</SL__arrayElement></arrayIndices>"
        "</ddo>"
    )
    control = _panel(tmp_path, array)
    assert control.control_type == "indArr"
    assert vi_server_class("indArr", None) == "Array"
    assert control.starting_properties["index_values"] == [2]
    assert control.element_control_type == "stdNum"


@pytest.mark.needs_samples
def test_a_map_typedef_instance_has_its_class_and_row_facts_in_the_panel_record(
    tmp_path: Path,
) -> None:
    vi = Path(
        ".lvkit/cache/samples/measurement-plugin-labview/Source/Runtime/Clients"
        "/Session Management V1/Session Reservation/Resolve Pin Groups to Pins.vi"
    )
    if not vi.exists():
        pytest.skip(f"corpus VI missing: {vi}")
    result = generate_python(
        vi, tmp_path / "out", userlib_root=OPENG_USERLIB, panel=True
    )
    out = Path(result["output_dir"])
    (module,) = out.rglob("resolve_pin_groups_to_pins.py")
    (panel,) = out.rglob("resolve_pin_groups_to_pins_panel.py")
    text = module.read_text(encoding="utf-8")
    assert "'group_mappings': 'Map'" in text
    assert "'group_mappings': {'index_values': [0]}" in text
    assert "Class0186" not in text
    assert "the panel has no widget for the Map control" in panel.read_text(
        encoding="utf-8"
    )
