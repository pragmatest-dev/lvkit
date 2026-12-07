"""The ``STR`` sections of a VI annotate the reference controls and constants whose
tag part's ``variantIndex`` equals the section's ``Index``."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from lvkit.parser.refnum_tag_reader import read_refnum_tag, read_refnum_tag_node
from lvkit.parser.session_class import read_session_classes
from lvkit.refnum_tag import RefnumTagNode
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


def _refnum(index: int) -> ET.Element:
    return ET.fromstring(
        '<ddo class="stdRefNum" uid="1"><partsList>'
        '<SL__arrayElement class="stdTag" uid="2"><tagType>3</tagType>'
        f"<variantIndex>{index}</variantIndex><tagDLLPath />"
        "<tagDLLName>[NULL]</tagDLLName></SL__arrayElement></partsList></ddo>"
    )


def test_a_tag_takes_the_section_its_variant_index_names() -> None:
    sessions = read_session_classes(ET.fromstring(_MAIN))
    tag = read_refnum_tag(_refnum(2), sessions)
    assert tag is not None and tag.session_class == _FGEN
    tag = read_refnum_tag(_refnum(3), sessions)
    assert tag is not None and tag.session_class == _SOCKET


def test_a_constants_tag_nodes_take_their_sections() -> None:
    sessions = read_session_classes(ET.fromstring(_MAIN))
    field = _refnum(2)
    field.tag = "SL__arrayElement"
    field.set("uid", "3")
    plain = ET.fromstring('<SL__arrayElement class="stdNum" uid="1" />')
    cluster = ET.fromstring(
        '<ddo class="stdClust" uid="9"><ddoList><SL__arrayElement uid="1" />'
        '<SL__arrayElement uid="3" /></ddoList><paneHierarchy class="pane" uid="4">'
        "<zPlaneList /></paneHierarchy></ddo>"
    )
    zplane = cluster.find("paneHierarchy/zPlaneList")
    assert zplane is not None
    zplane.extend([plain, field])
    node = read_refnum_tag_node(cluster, sessions)
    assert node is not None
    assert node.fields[0] == RefnumTagNode()
    tag = node.fields[1].tag
    assert tag is not None and tag.session_class == _FGEN


def test_an_empty_section_and_an_unlisted_index_annotate_nothing() -> None:
    sessions = read_session_classes(ET.fromstring(_MAIN))
    for index in (4, 9):
        tag = read_refnum_tag(_refnum(index), sessions)
        assert tag is not None and tag.session_class is None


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
    tag = read_refnum_tag(_refnum(2), read_session_classes(ET.fromstring("<VI />")))
    assert tag is not None and tag.session_class is None
