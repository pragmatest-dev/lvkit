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
from collections.abc import Callable
from pathlib import Path

from ..text_encoding import decode_labview_text

_LENGTH_OFFSET = 72
_TEXT_OFFSET = _LENGTH_OFFSET + 4
_HEAP_SUFFIXES = ("_BDHb.xml", "_FPHb.xml")
_RECORD_NUMBER = re.compile(r"[0-9A-Fa-f]+")


def _stem(heap_xml: Path) -> str | None:
    for suffix in _HEAP_SUFFIXES:
        if heap_xml.name.endswith(suffix):
            return heap_xml.name[: -len(suffix)]
    return None


def main_xml_of(heap_xml: Path) -> Path | None:
    """The main XML of the VI whose block-diagram or front-panel XML is
    ``heap_xml`` (it holds the VI's ``vers`` language), or None for any other
    file."""
    stem = _stem(heap_xml)
    return None if stem is None else heap_xml.with_name(f"{stem}.xml")


def read_text_record(
    heap_xml: Path, record: int, encoding: str | None = None
) -> str | None:
    """The text of text record ``record`` of the VI whose block-diagram or
    front-panel XML is ``heap_xml``, decoded with the VI's text ``encoding`` (the
    platform's when None), or ``None`` when the sidecar is missing or its length
    does not match its text."""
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
    return decode_labview_text(data[_TEXT_OFFSET:], encoding).strip()


def inline_text_records(
    root: ET.Element, heap_xml: Path, vi_encoding: Callable[[], str | None]
) -> None:
    """Give, in place, each ``<textRec>`` that names a text record the record's
    text as its ``<text>`` child, decoded with the encoding ``vi_encoding``
    gives (asked once, at the first record). A record whose sidecar is missing
    or unreadable stays as it was."""
    if _stem(heap_xml) is None:
        return
    encoding: str | None = None
    asked = False
    for rec in root.iter("textRec"):
        number = (rec.text or "").strip()
        if len(rec) or not _RECORD_NUMBER.fullmatch(number):
            continue
        if not asked:
            encoding, asked = vi_encoding(), True
        text = read_text_record(heap_xml, int(number, 16), encoding)
        if text is not None:
            ET.SubElement(rec, "text").text = text
