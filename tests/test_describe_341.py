"""What describe prints for an Event structure's frames and for a Bundle / Unbundle
By Name (#341), from tiny diagrams, with the neighbouring Case structure and
subVI lines unchanged."""

from __future__ import annotations

from pathlib import Path

from tests import structure_xml_cases as cases
from tests.error_diagrams import (
    Project,
    Vi,
    bundle,
    project,  # noqa: F401  (the fixture)
    unbundle,
)
from tests.panel_diagrams import REINIT_TO_DEFAULT, bound_method, value_property
from tests.structure_diagrams import front_panel_xml, load

NAME = "NMuxName.vi"


def _operations(text: str) -> list[str]:
    return text.split("## Operations\n", 1)[1].splitlines()


def test_an_event_structure_frame_is_named_by_its_event_and_control(
    tmp_path: Path,
) -> None:
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml({10: "stop"}, {}), encoding="utf-8"
    )
    text = load(tmp_path, cases.event_on_control_xml()).describe
    assert _operations(text) == [
        "Event Structure",
        "  Frame [0] Timeout:",
        "    (empty)",
        '  Frame [1] "stop": Value Change:',
        "    (empty)",
    ]
    assert "  Event structure (2 frames)" in text.splitlines()


def test_a_case_structure_keeps_its_frames_and_summary(tmp_path: Path) -> None:
    text = load(tmp_path, cases.case_xml()).describe
    assert 'Case structure (2 frames, gated on "True")' in text
    assert _operations(text) == [
        "Case Structure (2 frames)",
        '  Frame "False":',
        "    (pass-through)",
        '  Frame "True":',
        "    (unnamed): I32 = 1",
        "Increment [prim 1057]",
    ]


def test_an_unbundle_by_name_lists_its_cluster_and_fields(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi(NAME)
    ein = vi.error_in()
    code = vi.indicator("code", 1)
    ids = unbundle(vi, [("code", 1)])
    vi.wire(ein, ids["cluster"])
    vi.wire(ids["code"], code)
    project.add(vi)
    assert _operations(project.views(NAME).describe) == [
        "Unbundle By Name(input cluster) -> code"
    ]


def test_a_bundle_by_name_lists_its_cluster_and_fields(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi(NAME)
    ein = vi.error_in()
    eout = vi.error_out()
    ids = bundle(vi, [("code", 1)])
    vi.wire(ein, ids["cluster in"])
    vi.wire(vi.int_constant(3), ids["code"])
    vi.wire(ids["cluster out"], eout)
    project.add(vi)
    lines = _operations(project.views(NAME).describe)
    assert "Bundle By Name(input cluster, code) -> output cluster" in lines


def _property_vi() -> Vi:
    vi = Vi(NAME)
    out = vi.indicator("out", 1, ddo_class="stdNum")
    value, visible = value_property(vi, out, ["Value", "Visible"])
    vi.wire(vi.int_constant(3), value)
    vi.wire(vi.bool_constant(True), visible)
    return vi


def test_a_property_node_lists_its_properties(
    project: Project,  # noqa: F811
) -> None:
    project.add(_property_vi())
    (line,) = [
        row for row in _operations(project.views(NAME).describe) if "Property" in row
    ]
    assert line == "Property Node [Property Node](Value, Visible)"


def test_an_invoke_node_names_its_method(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi(NAME)
    out = vi.indicator("out", 1, ddo_class="stdNum")
    bound_method(vi, out, "Reinit To Default", REINIT_TO_DEFAULT, "Num")
    project.add(vi)
    (line,) = [
        row for row in _operations(project.views(NAME).describe) if "Invoke" in row
    ]
    assert line == "Invoke Node [Reinit To Default]"


def test_a_primitive_with_fixed_terminals_keeps_its_one_liner(
    tmp_path: Path,
) -> None:
    text = load(tmp_path, cases.case_xml()).describe
    assert "Increment [prim 1057]" in _operations(text)
