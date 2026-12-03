"""Read the text a VI saved by an older LabVIEW keeps in numbered text records.

Such a VI writes a label's or a formula's text not into the heap but into a
numbered text record: the heap holds only ``<textRec>28</textRec>`` (the number
in hex), and pylabview leaves the record as the raw sidecar ``<stem>_TRec<n>.bin``
(n in decimal) next to the heap XML. The record is a 72-byte header, a
big-endian 4-byte text length at offset 72, then the text. The records of the
front panel and of the block diagram share one numbering.

``inline_text_records`` puts each record's text where a newer save keeps it, as
``textRec/text``, so every reader of a label or a formula reads one place.
"""

from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from ..text_encoding import labview_text_encoding, vers_language_of

_LENGTH_OFFSET = 72
_TEXT_OFFSET = _LENGTH_OFFSET + 4
_HEAP_SUFFIXES = ("_BDHb.xml", "_FPHb.xml")
_RECORD_NUMBER = re.compile(r"[0-9A-Fa-f]+")


def _stem(heap_xml: Path) -> str | None:
    for suffix in _HEAP_SUFFIXES:
        if heap_xml.name.endswith(suffix):
            return heap_xml.name[: -len(suffix)]
    return None


def _vi_encoding(heap_xml: Path, stem: str) -> str:
    """The VI's text encoding, from its own ``vers`` language in the main XML
    beside the heap (the platform's when that file is missing)."""
    main_xml = heap_xml.with_name(f"{stem}.xml")
    if not main_xml.is_file():
        return labview_text_encoding()
    return labview_text_encoding(vers_language_of(ET.parse(main_xml).getroot()))


def read_text_record(
    heap_xml: Path, record: int, encoding: str | None = None
) -> str | None:
    """The text of text record ``record`` of the VI whose block-diagram or
    front-panel XML is ``heap_xml``, decoded with the VI's text ``encoding``, or
    ``None`` when the sidecar is missing or its length does not match its text."""
    stem = _stem(heap_xml)
    if stem is None:
        return None
    sidecar = heap_xml.with_name(f"{stem}_TRec{record}.bin")
    if not sidecar.is_file():
        return None
    data = sidecar.read_bytes()
    if len(data) < _TEXT_OFFSET:
        return None
    (length,) = struct.unpack(">I", data[_LENGTH_OFFSET:_TEXT_OFFSET])
    if len(data) != _TEXT_OFFSET + length:
        return None
    text = data[_TEXT_OFFSET:]
    return text.decode(
        encoding or _vi_encoding(heap_xml, stem), errors="replace"
    ).strip()


def inline_text_records(root: ET.Element, heap_xml: Path) -> None:
    """Give, in place, each ``<textRec>`` that names a text record the record's
    text as its ``<text>`` child. A record whose sidecar is missing or unreadable
    stays as it was."""
    stem = _stem(heap_xml)
    if stem is None:
        return
    encoding: str | None = None
    for rec in root.iter("textRec"):
        number = (rec.text or "").strip()
        if len(rec) or not _RECORD_NUMBER.fullmatch(number):
            continue
        if encoding is None:
            encoding = _vi_encoding(heap_xml, stem)
        text = read_text_record(heap_xml, int(number, 16), encoding)
        if text is not None:
            ET.SubElement(rec, "text").text = text
