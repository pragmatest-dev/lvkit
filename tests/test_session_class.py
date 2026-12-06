"""The ``STR`` sections of a VI annotate the reference controls and constants whose
tag part's ``variantIndex`` equals the section's ``Index``."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from lvkit.parser.models import (
    ParsedBlockDiagram,
    ParsedConstant,
    ParsedFPControl,
    ParsedFrontPanel,
)
from lvkit.parser.session_class import attach_session_classes, read_session_classes
from lvkit.refnum_tag import RefnumTag, RefnumTagNode
from lvkit.session_class import SessionClass

_MAIN = """<VI><STR>
  <Section Index="2" Format="inline">
    <LVVariant HasVarItem2="1" VarType2="0" Version="auto">
      <DataType Index="0" Type="Void" Format="inline" />
      <Attributes>
        <LVVariant Name="displayFilter" HasVarItem2="1" VarType2="0" Version="auto">
          <DataType Index="0" Type="NumUInt32" Prop1="0" Format="inline" />
          <DataFill><U32>69635</U32></DataFill>
        </LVVariant>
        <LVVariant Name="typeClass" HasVarItem2="1" VarType2="0" Version="auto">
          <DataType Index="0" Type="String" Prop1="0xFFFFFFFF" Format="inline" />
          <DataFill><String>niFgen</String></DataFill>
        </LVVariant>
      </Attributes>
      <DataFill><Void /></DataFill>
    </LVVariant>
  </Section>
  <Section Index="3" Format="inline">
    <LVVariant HasVarItem2="1" VarType2="0" Version="auto">
      <DataType Index="0" Type="Void" Format="inline" />
      <Attributes>
        <LVVariant Name="classString" HasVarItem2="1" VarType2="0" Version="auto">
          <DataType Index="0" Type="String" Prop1="0xFFFFFFFF" Format="inline" />
          <DataFill><String>?*::(INSTR|SOCKET)</String></DataFill>
        </LVVariant>
        <LVVariant Name="isRTContext" HasVarItem2="1" VarType2="0" Version="auto">
          <DataType Index="0" Type="NumUInt32" Prop1="0" Format="inline" />
          <DataFill><U32>0</U32></DataFill>
        </LVVariant>
        <LVVariant Name="device" HasVarItem2="1" VarType2="0" Version="auto">
          <DataType Index="0" Type="Tag" Format="inline" />
          <DataFill><Tag /></DataFill>
        </LVVariant>
        <LVVariant Name="somethingNew" HasVarItem2="1" VarType2="0" Version="auto">
          <DataType Index="0" Type="String" Prop1="0xFFFFFFFF" Format="inline" />
          <DataFill><String>x</String></DataFill>
        </LVVariant>
      </Attributes>
      <DataFill><Void /></DataFill>
    </LVVariant>
  </Section>
  <Section Index="4" Format="inline" />
</STR></VI>
"""

_FGEN = SessionClass(type_class="niFgen", display_filter=69635)
_SOCKET = SessionClass(
    class_string="?*::(INSTR|SOCKET)",
    is_rt_context=0,
    device="",
    other=(("somethingNew", "x"),),
)


def test_each_non_empty_section_is_read_by_its_index() -> None:
    sessions = read_session_classes(ET.fromstring(_MAIN))
    assert sessions == {2: _FGEN, 3: _SOCKET}


def _control(uid: str, index: int | None) -> ParsedFPControl:
    control = ParsedFPControl(
        uid=uid,
        name=uid,
        control_type="stdRefNum",
        bounds=(0, 0, 10, 10),
        is_indicator=False,
    )
    if index is not None:
        control.refnum_tag = RefnumTag(tag_code=3, variant_index=index)
    return control


def test_a_tag_takes_the_section_its_variant_index_names() -> None:
    cluster = _control("c", None)
    inner = _control("inner", 3)
    cluster.children = [inner]
    panel = ParsedFrontPanel(
        controls=[_control("a", 2), cluster, _control("none", None)],
        panel_bounds=(0, 0, 100, 100),
    )
    constant = ParsedConstant(uid="k", type_desc="TypeID(1)", value=None)
    constant.refnum_tags = RefnumTagNode(
        fields=(
            RefnumTagNode(),
            RefnumTagNode(tag=RefnumTag(tag_code=3, variant_index=2)),
        )
    )
    bd = ParsedBlockDiagram(nodes=[], constants=[constant], wires=[])
    attach_session_classes(ET.fromstring(_MAIN), panel, bd)
    a, _, none = panel.controls
    assert a.refnum_tag is not None and a.refnum_tag.session_class == _FGEN
    assert inner.refnum_tag is not None and inner.refnum_tag.session_class == _SOCKET
    assert none.refnum_tag is None
    assert constant.refnum_tags is not None
    assert constant.refnum_tags.fields[0] == RefnumTagNode()
    tag = constant.refnum_tags.fields[1].tag
    assert tag is not None and tag.session_class == _FGEN


def test_an_empty_section_and_an_unlisted_index_annotate_nothing() -> None:
    panel = ParsedFrontPanel(
        controls=[_control("empty", 4), _control("unlisted", 9)],
        panel_bounds=(0, 0, 100, 100),
    )
    attach_session_classes(
        ET.fromstring(_MAIN),
        panel,
        ParsedBlockDiagram(nodes=[], constants=[], wires=[]),
    )
    assert all(
        c.refnum_tag is not None and c.refnum_tag.session_class is None
        for c in panel.controls
    )


def test_parse_vi_joins_the_sections(tmp_path: Path) -> None:
    from lvkit.parser import parse_vi

    (tmp_path / "S_BDHb.xml").write_text(
        '<SL__rootObject class="oHExt" uid="1"><root class="diag" uid="2" />'
        "</SL__rootObject>",
        encoding="utf-8",
    )
    (tmp_path / "S_FPHb.xml").write_text(
        '<SL__rootObject class="oHExt" uid="1"><root class="supC" uid="2">'
        '<ddoList><SL__arrayElement uid="10" /></ddoList>'
        '<paneHierarchy class="pane" uid="3"><zPlaneList>'
        '<SL__arrayElement class="fPDCO" uid="10">'
        '<ddo class="stdRefNum" uid="11"><objFlags>0</objFlags>'
        "<bounds>(0, 0, 20, 20)</bounds><partsList>"
        '<SL__arrayElement class="stdTag" uid="12"><tagType>3</tagType>'
        "<variantIndex>2</variantIndex><tagDLLPath />"
        "<tagDLLName>[NULL]</tagDLLName></SL__arrayElement>"
        "</partsList></ddo></SL__arrayElement>"
        "</zPlaneList></paneHierarchy></root></SL__rootObject>",
        encoding="utf-8",
    )
    (tmp_path / "S.xml").write_text(_MAIN, encoding="utf-8")
    vi = parse_vi(
        bd_xml=tmp_path / "S_BDHb.xml",
        fp_xml=tmp_path / "S_FPHb.xml",
        main_xml=tmp_path / "S.xml",
    )
    (control,) = vi.front_panel.controls
    assert control.refnum_tag is not None
    assert control.refnum_tag.session_class == _FGEN


def test_a_vi_with_no_str_block_is_unchanged() -> None:
    panel = ParsedFrontPanel(controls=[_control("a", 2)], panel_bounds=(0, 0, 1, 1))
    attach_session_classes(
        ET.fromstring("<VI />"),
        panel,
        ParsedBlockDiagram(nodes=[], constants=[], wires=[]),
    )
    tag = panel.controls[0].refnum_tag
    assert tag is not None and tag.session_class is None
