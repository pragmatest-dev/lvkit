"""A connector-pane slot's ``ThrallSources`` lists slot numbers of the same pane:
they reach ``PaneSlot.follows``."""

from __future__ import annotations

from pathlib import Path

from lvkit.parser.type_mapping import parse_vctp_types

_MAIN_XML = """<?xml version='1.0' encoding='utf-8'?>
<VI><VCTP><Section Index="0" Format="inline">
  <TypeDesc Type="Boolean" Format="inline" Label="stop" />
  <TypeDesc Type="NumInt32" Format="inline" Label="count" />
  <TypeDesc Type="Void" Format="inline" />
  <TypeDesc Type="Function" Format="inline">
    <TypeDesc TypeID="1" Flags="0x0D0B">
      <ThrallSources>  2</ThrallSources>
    </TypeDesc>
    <TypeDesc TypeID="2" Flags="0x0000" />
    <TypeDesc TypeID="0" Flags="0x1200" />
    <TypeDesc TypeID="1" Flags="0x1200">
      <ThrallSources>0 2</ThrallSources>
    </TypeDesc>
  </TypeDesc>
  <TypeDesc Type="Refnum" RefType="LVObjCtl" Format="inline">
    <TypeDesc TypeID="3" />
  </TypeDesc>
</Section></VCTP></VI>
"""


def test_the_listed_slot_numbers_are_kept_in_file_order(tmp_path: Path) -> None:
    main = tmp_path / "Pane.xml"
    main.write_text(_MAIN_XML, encoding="utf-8")
    pane = parse_vctp_types(main)[4].element_type.pane  # type: ignore[union-attr]
    assert pane is not None
    assert [(s.index, s.follows) for s in pane] == [
        (0, (2,)),
        (2, ()),
        (3, (0, 2)),
    ]


def test_a_slot_with_no_list_follows_nothing(tmp_path: Path) -> None:
    main = tmp_path / "Pane.xml"
    main.write_text(
        _MAIN_XML.replace("<ThrallSources>  2</ThrallSources>", "").replace(
            "<ThrallSources>0 2</ThrallSources>", ""
        ),
        encoding="utf-8",
    )
    pane = parse_vctp_types(main)[4].element_type.pane  # type: ignore[union-attr]
    assert pane is not None
    assert all(s.follows == () for s in pane)


def test_a_list_that_is_not_numbers_follows_nothing(tmp_path: Path) -> None:
    main = tmp_path / "Pane.xml"
    main.write_text(
        _MAIN_XML.replace("  2</ThrallSources>", "x</ThrallSources>"),
        encoding="utf-8",
    )
    pane = parse_vctp_types(main)[4].element_type.pane  # type: ignore[union-attr]
    assert pane is not None
    assert pane[0].follows == ()
