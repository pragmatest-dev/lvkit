"""A disable or type-specialization structure's ``defaultDiag``: the stored default
subdiagram, hex, absent means 0, ``FF`` means none. It rides into the graph node
and does not change ``activeDiag`` or the frames' flags."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.models import DisableStructureNode
from lvkit.parser.nodes.disable import extract_disable_structures
from tests.test_disable_parser import _build_disable_xml


def _structure(default_diag: str | None, **kw):
    root = _build_disable_xml(
        "390",
        active_diag=kw.pop("active_diag", "01"),
        active_label=" TARGET_TYPE==Windows ",
        frame_node_uids=[["401"], ["416"], ["420"]],
        **kw,
    )
    if default_diag is not None:
        comment = root.find("SL__arrayElement")
        assert comment is not None
        ET.SubElement(comment, "defaultDiag").text = default_diag
    return root


_CONDITIONS = [["A", "1"], ["B", "2"], []]


def test_conditional_disable_default_frame_is_the_frame_with_no_condition() -> None:
    root = _structure("02", conditions=_CONDITIONS)
    (ds,) = extract_disable_structures(root)
    assert ds.default_frame == 2
    assert ds.active_frame == 1
    assert [f.selector_value for f in ds.frames][2] == "Default"


def test_an_absent_default_diag_is_frame_zero() -> None:
    (ds,) = extract_disable_structures(_structure(None, conditions=_CONDITIONS))
    assert ds.default_frame == 0


def test_ff_is_no_default_frame() -> None:
    (ds,) = extract_disable_structures(_structure("FF", conditions=_CONDITIONS))
    assert ds.default_frame is None
    assert ds.active_frame == 1


def test_an_unparseable_default_diag_is_none() -> None:
    (ds,) = extract_disable_structures(_structure("zz", conditions=_CONDITIONS))
    assert ds.default_frame is None


def test_type_specialization_default_frame_is_read_the_same_way() -> None:
    (ds,) = extract_disable_structures(_structure("01", type_spec=True))
    assert ds.kind.value == "type_spec"
    assert ds.default_frame == 1
    assert [f.selector_value for f in ds.frames] == ["[0]", "[1]", "[2]"]


def test_diagram_disable_default_frame_is_read_beside_its_active_frame() -> None:
    (ds,) = extract_disable_structures(_structure("00", active_diag="01"))
    assert ds.kind.value == "diagram"
    assert (ds.default_frame, ds.active_frame) == (0, 1)


def test_the_default_frame_does_not_change_the_frame_flags() -> None:
    with_default = extract_disable_structures(_structure("00", conditions=_CONDITIONS))[
        0
    ]
    without = extract_disable_structures(_structure(None, conditions=_CONDITIONS))[0]
    assert [f.is_default for f in with_default.frames] == [
        f.is_default for f in without.frames
    ]
    assert [f.selector_value for f in with_default.frames] == [
        f.selector_value for f in without.frames
    ]


def test_the_default_frame_reaches_the_graph_node(tmp_path: Path) -> None:
    root = _structure("02", conditions=_CONDITIONS)
    comment = root.find("SL__arrayElement")
    assert comment is not None
    bd = ET.Element("SL__rootObject", attrib={"class": "oHExt", "uid": "1"})
    top = ET.SubElement(bd, "root", attrib={"class": "diag", "uid": "2"})
    zplane = ET.SubElement(top, "zPlaneList")
    zplane.append(comment)
    path = tmp_path / "Default_BDHb.xml"
    path.write_text(ET.tostring(bd, encoding="unicode"), encoding="utf-8")

    graph = InMemoryVIGraph()
    graph.load_vi(path)
    vi_name = graph.list_vis()[0]
    node = next(
        n for n in graph.top_level_nodes(vi_name) if isinstance(n, DisableStructureNode)
    )
    assert node.default_frame == 2
    assert node.active_frame == 1
