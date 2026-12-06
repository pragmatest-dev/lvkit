"""A reference control's tag part (``stdTag``): the kind of name it holds, the DLL
of a user-defined tag, and the tag's number; they reach the control's and the
constant's type (``LVType.refnum_tag``)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.construction import _with_refnum_tag, _with_refnum_tags
from lvkit.models import ClusterField, LVType, LVTypeKind
from lvkit.parser.models import ParsedBlockDiagram
from lvkit.parser.nodes.constant import extract_constants
from lvkit.parser.refnum_tag_reader import read_refnum_tag
from lvkit.parser.vi import _parse_front_panel
from lvkit.refnum_tag import RefnumTag, RefnumTagKind, RefnumTagNode

_EMPTY_RELATIVE = "505448300000000400010000"
_ABSOLUTE = (
    "5054483000000027000000040A3C6E697368617265643E0A436F6D7061637452494F"
    "074C6162564945570432303133"
)


def _ref() -> LVType:
    return LVType(
        kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum", ref_type="IVIRef"
    )


def _tag(
    tag_type: str = "5",
    name: str = '"imaqcfgc.*"',
    path: str = _EMPTY_RELATIVE,
    index: str = "2",
) -> str:
    path_xml = f"<tagDLLPath>{path}</tagDLLPath>" if path else "<tagDLLPath />"
    return (
        '<SL__arrayElement class="stdTag" uid="434"><partID>8017</partID>'
        f"<tagType>{tag_type}</tagType><variantIndex>{index}</variantIndex>"
        f"{path_xml}<tagDLLName>{name}</tagDLLName></SL__arrayElement>"
    )


def _refnum(tag: str, uid: str = "431") -> str:
    return f'<ddo class="stdRefNum" uid="{uid}"><partsList>{tag}</partsList></ddo>'


def test_a_user_defined_tag_keeps_its_dll_and_number() -> None:
    tag = read_refnum_tag(ET.fromstring(_refnum(_tag())))
    assert tag == RefnumTag(
        tag_code=5, dll_name="imaqcfgc.*", dll_path='Path("")', variant_index=2
    )
    assert tag is not None and tag.tag_type == RefnumTagKind.USER_DEFINED


def test_a_path_with_components_reads_as_a_path() -> None:
    tag = read_refnum_tag(ET.fromstring(_refnum(_tag(path=_ABSOLUTE))))
    assert tag is not None
    assert tag.dll_path == 'Path("/<nishared>/CompactRIO/LabVIEW/2013")'


def test_no_name_and_no_path_read_as_none() -> None:
    tag = read_refnum_tag(
        ET.fromstring(_refnum(_tag(tag_type="9", name="[NULL]", path="")))
    )
    assert tag == RefnumTag(tag_code=9, dll_name=None, dll_path=None, variant_index=2)
    assert tag is not None and tag.tag_type == RefnumTagKind.DAQMX_TASK_NAME


def test_a_tag_number_the_table_does_not_name_is_kept_raw() -> None:
    tag = read_refnum_tag(ET.fromstring(_refnum(_tag(tag_type="6"))))
    assert tag is not None
    assert tag.tag_code == 6
    assert tag.tag_type is None


def test_every_tag_number_the_samples_use_has_a_member() -> None:
    assert [RefnumTagKind(n).name for n in (3, 4, 5, 9, 10, 11, 12, 13, 14)] == [
        "IVI_LOGICAL_NAME",
        "VISA_RESOURCE_NAME",
        "USER_DEFINED",
        "DAQMX_TASK_NAME",
        "DAQMX_CHANNEL",
        "DAQMX_SCALE_NAME",
        "DAQMX_DEVICE_NAME",
        "DAQMX_TERMINAL",
        "DAQMX_PHYSICAL_CHANNEL",
    ]


def test_a_reference_without_a_tag_part_has_none() -> None:
    assert read_refnum_tag(ET.fromstring('<ddo class="stdRefNum" uid="1" />')) is None
    assert read_refnum_tag(ET.fromstring(_refnum(""))) is None


def _panel(tmp_path: Path, control: str):
    fp_xml = tmp_path / "Tag_FPHb.xml"
    fp_xml.write_text(
        '<SL__rootObject class="oHExt" uid="1"><root class="supC" uid="2">'
        '<ddoList><SL__arrayElement uid="10" /></ddoList>'
        '<paneHierarchy class="pane" uid="3"><zPlaneList>'
        f'<SL__arrayElement class="fPDCO" uid="10">{control}</SL__arrayElement>'
        "</zPlaneList></paneHierarchy></root></SL__rootObject>",
        encoding="utf-8",
    )
    return _parse_front_panel(
        fp_xml, ParsedBlockDiagram(nodes=[], constants=[], wires=[])
    )


def test_a_front_panel_control_and_its_terminal_type_carry_the_tag(
    tmp_path: Path,
) -> None:
    (control,) = _panel(tmp_path, _refnum(_tag(tag_type="3", name="[NULL]"))).controls
    assert control.refnum_tag is not None
    assert control.refnum_tag.tag_type == RefnumTagKind.IVI_LOGICAL_NAME
    control.lv_type = _ref()
    graph = InMemoryVIGraph()
    terminal = graph._front_panel_only_terminal("v", control, None, None)  # noqa: SLF001
    assert terminal.lv_type is not None
    assert terminal.lv_type.refnum_tag == control.refnum_tag


def test_an_array_control_gives_its_tag_to_the_element_type(tmp_path: Path) -> None:
    array = (
        '<ddo class="indArr" uid="20"><objFlags>0</objFlags>'
        f"{_refnum(_tag(tag_type='4', name='[NULL]'), '21')}</ddo>"
    )
    (control,) = _panel(tmp_path, array).controls
    assert control.refnum_tag is not None
    assert control.refnum_tag.tag_type == RefnumTagKind.VISA_RESOURCE_NAME
    typed = _with_refnum_tag(
        LVType(kind=LVTypeKind.ARRAY, element_type=_ref()),
        control.refnum_tag,
    )
    assert typed is not None and typed.element_type is not None
    assert typed.refnum_tag is None
    assert typed.element_type.refnum_tag == control.refnum_tag


def test_a_refnum_without_a_tag_part_has_no_tag_on_its_type(tmp_path: Path) -> None:
    (control,) = _panel(tmp_path, _refnum("")).controls
    assert control.refnum_tag is None
    plain = _ref()
    assert _with_refnum_tag(plain, control.refnum_tag) is plain


def _constant_root(display: str) -> ET.Element:
    return ET.fromstring(
        "<root><nodeList>"
        '<SL__arrayElement class="term" uid="50">'
        '<dco class="bDConstDCO" uid="51"><typeDesc>TypeID(1)</typeDesc>'
        f"{display}<ConstValue>00</ConstValue>"
        "</dco></SL__arrayElement></nodeList></root>"
    )


def test_a_reference_constant_carries_its_tag() -> None:
    (const,) = extract_constants(_constant_root(_refnum(_tag(tag_type="14"))))
    assert const.refnum_tags is not None
    assert const.refnum_tags.tag is not None
    assert const.refnum_tags.tag.tag_type == RefnumTagKind.DAQMX_PHYSICAL_CHANNEL


def test_a_typedef_cluster_constant_has_a_tag_per_reference_field() -> None:
    field = (
        '<SL__arrayElement class="stdBool" uid="61"><objFlags>0</objFlags>'
        "</SL__arrayElement>"
    )
    refnum_field = (
        '<SL__arrayElement class="stdRefNum" uid="62"><partsList>'
        f"{_tag(tag_type='3', name='[NULL]')}</partsList></SL__arrayElement>"
    )
    cluster = (
        '<ddo class="typeDef" uid="52"><partsList>'
        '<SL__arrayElement class="stdClust" uid="60"><typeDesc>TypeID(1)</typeDesc>'
        '<ddoList><SL__arrayElement uid="61" /><SL__arrayElement uid="62" />'
        "</ddoList><paneHierarchy><zPlaneList>"
        f"{field}{refnum_field}</zPlaneList></paneHierarchy>"
        "</SL__arrayElement></partsList></ddo>"
    )
    (const,) = extract_constants(_constant_root(cluster))
    node = const.refnum_tags
    assert node is not None and node.tag is None
    assert [f.tag is not None for f in node.fields] == [False, True]
    cluster_type = LVType(
        kind=LVTypeKind.CLUSTER,
        fields=[
            ClusterField(name="flag", type=LVType(kind=LVTypeKind.PRIMITIVE)),
            ClusterField(name="session", type=_ref()),
        ],
    )
    typed = _with_refnum_tags(cluster_type, node)
    assert typed is not None and typed.fields is not None
    assert [f.type.refnum_tag is not None for f in typed.fields] == [False, True]


def test_a_cluster_whose_field_count_differs_is_left_as_it_is() -> None:
    cluster_type = LVType(
        kind=LVTypeKind.CLUSTER,
        fields=[ClusterField(name="a", type=_ref())],
    )
    node = RefnumTagNode(fields=(RefnumTagNode(), RefnumTagNode(tag=RefnumTag(3))))
    assert _with_refnum_tags(cluster_type, node) is cluster_type
