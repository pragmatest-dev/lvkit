"""pylabview patches to type descriptors: (6) a type that fails to export becomes
a stub in its slot; (14) a User Defined Tag Flatten refnum (RefType 29) reads its
type name the way a User Defined refnum (RefType 21) does."""

from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from xml.etree import ElementTree

import pylabview.LVblock as lv_block  # type: ignore[import-untyped]
import pytest
from pylabview import LVdatatype, LVdatatyperef  # type: ignore[import-untyped]
from pylabview.LVmisc import decodeVersion  # type: ignore[import-untyped]

import lvkit.extractor  # noqa: F401  (installs the pylabview patches)
from lvkit.cache_paths import LibraryRoots
from lvkit.extractor import extract_vi_xml
from tests.samples import SAMPLES_ROOT

# The body of an IMAQ image refnum's descriptor, after its 16-bit kind: the
# class (``IMAQImage``), a 2-byte first-client flag, the client's index (157)
# and the type name (``IMAQImage``).
_BODY = b"\x09IMAQImage\x00\x01\x00\x9d\x09IMAQImage"
# A LabVIEW version that has the first-client field and no trailing variant.
_VERSION = decodeVersion(0x08600000)


def _refnum(ctor: Any) -> Any:
    vi = SimpleNamespace(getFileVersion=lambda: _VERSION, src_fname="t.vi")
    td_obj = SimpleNamespace(index=0, otype=0x70, objects=[], clients=[])
    return ctor(vi, None, td_obj, 29, SimpleNamespace(verbose=0))


def test_the_tag_flatten_refnum_reads_its_class_client_and_type_name() -> None:
    refnum = _refnum(LVdatatyperef.RefnumUsrDefTagFlt)
    refnum.parseRSRCData(io.BytesIO(_BODY))
    assert refnum.td_obj.ident == b"IMAQImage"
    assert refnum.td_obj.typeName == b"IMAQImage"
    assert [c.index for c in refnum.td_obj.clients] == [157]


def test_the_tag_flatten_refnum_writes_its_type_name_to_the_xml() -> None:
    refnum = _refnum(LVdatatyperef.RefnumUsrDefTagFlt)
    refnum.parseRSRCData(io.BytesIO(_BODY))
    element = ElementTree.Element("TypeDesc")
    refnum.exportXML(element, "t")
    assert element.get("Ident") == "IMAQImage"
    assert element.get("TypeName") == "IMAQImage"


def test_the_tag_flatten_refnum_writes_back_the_bytes_it_read() -> None:
    refnum = _refnum(LVdatatyperef.RefnumUsrDefTagFlt)
    refnum.parseRSRCData(io.BytesIO(_BODY))
    assert refnum.prepareRSRCData() == _BODY
    assert refnum.expectedRSRCSize() == len(_BODY)


def test_a_user_defined_refnum_is_read_as_before() -> None:
    refnum = _refnum(LVdatatyperef.RefnumUsrDefined)
    refnum.parseRSRCData(io.BytesIO(_BODY))
    assert refnum.td_obj.typeName == b"IMAQImage"
    assert refnum.prepareRSRCData() == _BODY


@pytest.mark.needs_samples
def test_an_imaq_image_refnum_is_extracted_not_stubbed() -> None:
    found = list(SAMPLES_ROOT.rglob("pco.camera_Simple_Example_IMAQ.vi"))
    if not found:
        pytest.skip("pco.camera_Simple_Example_IMAQ sample not present")
    _bd, _fp, main = extract_vi_xml(found[0], force=True, roots=LibraryRoots())
    assert main is not None
    text = Path(main).read_text(errors="replace", encoding="utf-8")
    assert "corrupt-stub" not in text
    assert 'RefType="UsrDefTagFlt"' in text
    assert 'TypeName="IMAQImage"' in text


def _descriptor(index: int, otype: Any, exporter: Any, raw: bytes = b"") -> Any:
    return SimpleNamespace(
        index=index,
        otype=otype,
        full_name="",
        purpose="",
        raw_data=raw,
        labels=[],
        clients=[],
        parseData=lambda: None,
        exportXML=exporter,
        exportXMLFinish=lambda elem: None,
    )


def test_a_type_that_fails_to_export_becomes_a_stub_in_its_slot() -> None:
    def good(elem: Any, fname: str) -> None:
        elem.set("Format", "inline")

    def bad(elem: Any, fname: str) -> None:
        raise ValueError("misaligned type")

    kinds = LVdatatype.TD_FULL_TYPE
    queue_kind = LVdatatyperef.REFNUM_TYPE.Queue.value.to_bytes(2, "big")
    pool = [
        _descriptor(0, kinds.NumInt32, good),
        _descriptor(1, kinds.Refnum, bad, raw=b"\x00\x00\x00\x00" + queue_kind),
        _descriptor(2, kinds.NumInt32, good),
    ]
    section = SimpleNamespace(content=[SimpleNamespace(nested=d) for d in pool])
    section_elem = ElementTree.Element("Section")
    owner = SimpleNamespace(po=SimpleNamespace(raw_connectors=False))
    lv_block.VCTP.exportXMLTypeDescList(owner, section_elem, 0, section, "f")
    descs = section_elem.findall("TypeDesc")
    assert [d.get("Format") for d in descs] == ["inline", "corrupt-stub", "inline"]
    assert descs[1].get("RefType") == "Queue"
