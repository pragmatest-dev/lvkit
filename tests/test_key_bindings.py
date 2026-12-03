"""A front panel's ``keyMappingList``: each ``KeyMappingBinding`` reaches the
control its ``Obj`` names, with the stored ``Action`` and ``VKey`` numbers."""

from __future__ import annotations

from pathlib import Path

from lvkit.graph import InMemoryVIGraph
from lvkit.key_binding import KeyBinding
from lvkit.parser.models import ParsedBlockDiagram
from lvkit.parser.vi import _parse_front_panel


def _binding(obj: str, key: int, action: int) -> str:
    return (
        '<SL__arrayElement class="KeyMappingBinding">'
        f"<VKey>{key}</VKey><CharCode>0</CharCode><Mods>0</Mods>"
        f'<Action>{action}</Action><Obj uid="{obj}" /></SL__arrayElement>'
    )


def _bool(fpdco: str, ddo: str) -> str:
    return (
        f'<SL__arrayElement class="fPDCO" uid="{fpdco}">'
        f'<ddo class="stdBool" uid="{ddo}"><objFlags>0</objFlags>'
        "<bounds>(0, 0, 20, 20)</bounds></ddo></SL__arrayElement>"
    )


def _panel(tmp_path: Path, controls: str, bindings: str):
    fp_xml = tmp_path / "Keys_FPHb.xml"
    fp_xml.write_text(
        '<SL__rootObject class="oHExt" uid="1"><root class="supC" uid="2">'
        '<ddoList><SL__arrayElement uid="10" /></ddoList>'
        '<paneHierarchy class="pane" uid="3"><zPlaneList>'
        f"{controls}</zPlaneList></paneHierarchy>"
        '<keyMappingList class="keyMapList" uid="4">'
        f'<bindings elements="1">{bindings}</bindings></keyMappingList>'
        "</root></SL__rootObject>",
        encoding="utf-8",
    )
    return _parse_front_panel(
        fp_xml, ParsedBlockDiagram(nodes=[], constants=[], wires=[])
    )


def _key_problems(fp) -> list[str]:
    """The panel's unread objects that are key bindings (the tiny panel has no
    pane bounds, which is another phrase)."""
    return [what for what in fp.unread_objects if "key binding" in what]


def test_a_binding_reaches_the_control_its_object_names(tmp_path: Path) -> None:
    fp = _panel(tmp_path, _bool("10", "99"), _binding("99", 55, 2))
    (control,) = fp.controls
    assert control.key_bindings == (KeyBinding(action=2, key=55),)
    assert _key_problems(fp) == []


def test_two_bindings_on_one_control_keep_file_order(tmp_path: Path) -> None:
    fp = _panel(
        tmp_path,
        _bool("10", "99") + _bool("11", "98"),
        _binding("99", 45, 1) + _binding("98", 55, 0) + _binding("99", 15, 2),
    )
    first, second = fp.controls
    assert first.key_bindings == (
        KeyBinding(action=1, key=45),
        KeyBinding(action=2, key=15),
    )
    assert second.key_bindings == (KeyBinding(action=0, key=55),)


def test_a_binding_names_the_control_a_typedef_wraps(tmp_path: Path) -> None:
    wrapped = (
        '<SL__arrayElement class="fPDCO" uid="10">'
        '<ddo class="typeDef" uid="11"><objFlags>0</objFlags>'
        "<bounds>(0, 0, 20, 20)</bounds><partsList>"
        '<ddo class="stdBool" uid="671"><typeDesc>TypeID(1)</typeDesc>'
        "<objFlags>0</objFlags>"
        "<bounds>(0, 0, 20, 20)</bounds></ddo></partsList></ddo></SL__arrayElement>"
    )
    fp = _panel(tmp_path, wrapped, _binding("671", 55, 1))
    (control,) = fp.controls
    assert control.key_bindings == (KeyBinding(action=1, key=55),)


def test_a_binding_for_a_cluster_field_reaches_the_field(tmp_path: Path) -> None:
    cluster = (
        '<SL__arrayElement class="fPDCO" uid="10">'
        '<ddo class="stdClust" uid="20"><objFlags>0</objFlags>'
        "<bounds>(0, 0, 40, 40)</bounds>"
        '<ddoList><SL__arrayElement uid="21" /></ddoList>'
        "<paneHierarchy><zPlaneList>"
        '<SL__arrayElement class="stdBool" uid="21"><objFlags>0</objFlags>'
        "<bounds>(0, 0, 20, 20)</bounds></SL__arrayElement>"
        "</zPlaneList></paneHierarchy></ddo></SL__arrayElement>"
    )
    fp = _panel(tmp_path, cluster, _binding("21", 55, 1))
    (control,) = fp.controls
    assert control.key_bindings == ()
    (field,) = control.children
    assert field.key_bindings == (KeyBinding(action=1, key=55),)


def test_a_binding_that_names_no_control_is_reported(tmp_path: Path) -> None:
    fp = _panel(tmp_path, _bool("10", "99"), _binding("5", 55, 2))
    (control,) = fp.controls
    assert control.key_bindings == ()
    assert _key_problems(fp) == ["a key binding (object uid 5)"]


def test_a_panel_with_no_bindings_has_none(tmp_path: Path) -> None:
    fp = _panel(tmp_path, _bool("10", "99"), "")
    (control,) = fp.controls
    assert control.key_bindings == ()
    assert _key_problems(fp) == []


def test_the_front_panel_terminal_carries_the_bindings(tmp_path: Path) -> None:
    fp = _panel(tmp_path, _bool("10", "99"), _binding("99", 55, 2))
    graph = InMemoryVIGraph()
    terminal = graph._front_panel_only_terminal("v", fp.controls[0], None, None)  # noqa: SLF001
    assert terminal.key_bindings == (KeyBinding(action=2, key=55),)
