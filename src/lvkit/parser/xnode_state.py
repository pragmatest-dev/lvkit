"""Reader for the names an FPGA XNode keeps in its ``<StateData>``.

``<StateData>`` is hex of big-endian fields (layout and evidence:
``docs/_internal/design/labview-binary-format.md``, "An FPGA XNode's
``<StateData>``"). A string is a u32 byte count then its bytes. Only fields
whose meaning the bytes prove are read:

* the **leading name**: a string at offset 0, the resource the node is bound to
  (a FIFO, Memory, Handshake or I/O Property Node);
* a **label record**: ``u32 length, 4 x u16 rect (top, left, bottom, right) in
  the node's own coordinates, u32 2, text``, then ``ff ff ff fe`` (a space byte
  may sit before it). A label records what the node last drew and can be stale,
  so it names nothing; the reader locates it so no other field reads its bytes;
* an **interface descriptor**: ``<Interface>...</Interface>`` with a u16 byte
  count before it. Its ``<MethodSet>`` lists the methods of the resource;
* an **item record**: ``u32 length, name, [u16], u32 length, id``, the name of
  an item followed by the ``<id>`` of the terminal it is for. A record that
  binds a name to one of the node's terminal ids names that terminal.

Anything else stays unread: ``field_spans`` lists the bytes the fields above
account for, and ``first_unexplained`` the first byte they do not.
"""

from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass

_INTERFACE_OPEN = b"<Interface>"
_INTERFACE_CLOSE = b"</Interface>"
_LABEL_KIND = 2
_LABEL_TAIL = b"\xff\xff\xff\xfe"
_MAX_LABEL = 255
_MAX_NAME = 255
_ITEM_GAPS = (2, 0)
"""Bytes between an item's name and its terminal id: a u16 (an FPGA I/O Node's
second copy of an item, ``00 00`` or ``00 01``) or none (every other record
that carries an id). Measured on the 2002 cached XNodes."""


@dataclass(frozen=True)
class StateLabel:
    """A text the node draws, at its own rectangle (top, left, bottom, right);
    ``end`` is just past the record's ``ff ff ff fe`` tail."""

    offset: int
    end: int
    text: str
    rect: tuple[int, int, int, int]


@dataclass(frozen=True)
class StateField:
    """A span ``[offset, end)`` of the blob that a proven field accounts for."""

    offset: int
    end: int
    kind: str


def _printable_ascii(data: bytes) -> bool:
    return all(32 <= c < 127 for c in data)


def read_labels(raw: bytes) -> list[StateLabel]:
    """Every label record, in offset order. A record is its 16-byte head, its
    text and the ``ff ff ff fe`` tail: all three must hold."""
    labels: list[StateLabel] = []
    o = 0
    while o + 16 <= len(raw):
        length = int.from_bytes(raw[o : o + 4], "big")
        end = o + 16 + length
        if 0 < length <= _MAX_LABEL and end <= len(raw):
            top, left, bottom, right = struct.unpack(">4H", raw[o + 4 : o + 12])
            kind = int.from_bytes(raw[o + 12 : o + 16], "big")
            tail = raw[end : end + 5]
            if (
                kind == _LABEL_KIND
                and bottom > top
                and right > left
                and _printable_ascii(raw[o + 16 : end])
                and (tail.startswith(_LABEL_TAIL) or tail[1:].startswith(_LABEL_TAIL))
            ):
                text = raw[o + 16 : end].decode("ascii")
                past_tail = end + (4 if tail.startswith(_LABEL_TAIL) else 5)
                labels.append(
                    StateLabel(o, past_tail, text, (top, left, bottom, right))
                )
                o = past_tail
                continue
        o += 1
    return labels


def _string_at(raw: bytes, offset: int) -> tuple[str, int] | None:
    """The printable UTF-8 string with a u32 count at ``offset`` and the offset
    just past it, or None."""
    if offset + 4 > len(raw):
        return None
    n = int.from_bytes(raw[offset : offset + 4], "big")
    end = offset + 4 + n
    if n <= 1 or end > len(raw):
        return None
    try:
        text = raw[offset + 4 : end].decode("utf-8")
    except UnicodeDecodeError:
        return None
    if all(c.isprintable() or c in "\n\r\t" for c in text):
        return text, end
    return None


def interface_descriptors(raw: bytes) -> list[tuple[int, int, str]]:
    """Each ``<Interface>...</Interface>`` descriptor as ``(offset, end,
    xml)``, ``offset`` being its u16 byte count (equal to the XML's length)."""
    found: list[tuple[int, int, str]] = []
    at = raw.find(_INTERFACE_OPEN)
    while at >= 2:
        close = raw.find(_INTERFACE_CLOSE, at)
        if close < 0:
            break
        end = close + len(_INTERFACE_CLOSE)
        if int.from_bytes(raw[at - 2 : at], "big") == end - at:
            found.append((at - 2, end, raw[at:end].decode("utf-8", "replace")))
        at = raw.find(_INTERFACE_OPEN, end)
    return found


def leading_name(raw: bytes) -> str:
    """The string at offset 0 ("" when offset 0 is not text)."""
    found = _string_at(raw, 0)
    return found[0] if found is not None else ""


_GUID_SUFFIX = re.compile(r"\.\{[0-9A-Fa-f-]+\}$")


def strip_guid(name: str) -> str:
    """``"Mod4.{305F45FE-...}"`` -> ``"Mod4"``: a resource's trailing GUID is
    never shown."""
    return _GUID_SUFFIX.sub("", name)


def _name_ending_at(raw: bytes, end: int) -> tuple[int, str] | None:
    """The one counted string whose bytes end at ``end``: ``(offset, text)``;
    None when there is none or more than one."""
    found: list[tuple[int, str]] = []
    for n in range(1, min(_MAX_NAME, end - 4) + 1):
        start = end - n - 4
        if int.from_bytes(raw[start : start + 4], "big") != n:
            continue
        try:
            text = raw[start + 4 : end].decode("utf-8")
        except UnicodeDecodeError:
            continue
        if text.isprintable():
            found.append((start, text))
    return found[0] if len(found) == 1 else None


@dataclass(frozen=True)
class ItemRecord:
    """An item name and the terminal id that follows it."""

    offset: int
    end: int
    name: str
    terminal_id: str
    gap: int


def item_records(raw: bytes, terminal_ids: list[str]) -> list[ItemRecord]:
    """Every ``name, [u16], id`` record whose id is one of ``terminal_ids``."""
    ids = sorted({i for i in terminal_ids if i})
    patterns = {i: struct.pack(">I", len(i)) + i.encode() for i in ids}
    records: list[ItemRecord] = []
    for terminal_id in ids:
        pattern = patterns[terminal_id]
        at = raw.find(pattern)
        while at >= 0:
            end = at + len(pattern)
            if not _starts_a_record(raw, end, patterns.values()):
                for gap in _ITEM_GAPS:
                    name = _name_ending_at(raw, at - gap) if at - gap > 4 else None
                    if name is not None:
                        records.append(
                            ItemRecord(name[0], end, name[1], terminal_id, gap)
                        )
            at = raw.find(pattern, at + 1)
    return sorted(records, key=lambda r: (r.offset, r.gap))


def _starts_a_record(raw: bytes, at: int, patterns: Iterable[bytes]) -> bool:
    """Whether a terminal id's string follows at ``at`` (within an item's gap):
    the string before it is then a name whose own id comes next, not an id."""
    return any(raw.startswith(p, at + gap) for p in patterns for gap in _ITEM_GAPS)


def _records_for(records: list[ItemRecord], terminal_id: str) -> list[ItemRecord]:
    """The records that give ``terminal_id`` its name: those of the form with a
    u16 between name and id when the terminal has one, else of the form
    without."""
    mine = [r for r in records if r.terminal_id == terminal_id]
    for gap in _ITEM_GAPS:
        found = [r for r in mine if r.gap == gap]
        if found:
            return found
    return []


def bound_name(records: list[ItemRecord], terminal_id: str) -> str:
    """The name the item records give ``terminal_id``; "" when no record, or
    two records with different names, bind it."""
    names = {strip_guid(r.name) for r in _records_for(records, terminal_id)}
    return names.pop() if len(names) == 1 else ""


def selected_method(raw: bytes, terminal_ids: list[str]) -> str:
    """The method a resource node performs: the one terminal whose ``<id>`` is
    a ``<Method name=...>`` of the interface descriptor in the blob (a FIFO
    Write's data terminal is ``Write``). "" when no terminal id, or more than
    one, names a method of the descriptor."""
    chosen: set[str] = set()
    for _, _, xml in interface_descriptors(raw):
        try:
            root = ET.fromstring(xml)
        except ET.ParseError:
            continue
        methods = {
            m.get("name") for m in root.findall("./MethodSet/Method") if m.get("name")
        }
        chosen.update(i for i in terminal_ids if i in methods)
    return chosen.pop() if len(chosen) == 1 else ""


@dataclass(frozen=True)
class XNodeNames:
    """What an XNode's ``<StateData>`` proves: the bound resource (the
    header), the method the node performs, and the name each terminal's item
    record gives it (``terminal_names``, one per terminal id given, in order,
    "" where no record binds it)."""

    resource_name: str
    method_name: str
    terminal_names: list[str]


def decode_names(raw: bytes, terminal_ids: list[str]) -> XNodeNames:
    """Decode ``raw`` by its fields (module docstring). ``terminal_ids`` is the
    ``<id>`` of every terminal of the node, in termList order."""
    records = item_records(raw, terminal_ids)
    return XNodeNames(
        strip_guid(leading_name(raw)),
        selected_method(raw, terminal_ids),
        [bound_name(records, i) for i in terminal_ids],
    )


def field_spans(raw: bytes, terminal_ids: list[str]) -> list[StateField]:
    """The spans of ``raw`` that the proven fields account for, in offset
    order and without overlap."""
    spans: list[StateField] = []
    lead = _string_at(raw, 0)
    if lead is not None:
        spans.append(StateField(0, lead[1], "leading name"))
    spans.extend(StateField(lab.offset, lab.end, "label") for lab in read_labels(raw))
    spans.extend(
        StateField(start, end, "interface")
        for start, end, _ in interface_descriptors(raw)
    )
    records = item_records(raw, terminal_ids)
    for terminal_id in sorted({r.terminal_id for r in records}):
        spans.extend(
            StateField(r.offset, r.end, "item")
            for r in _records_for(records, terminal_id)
        )
    merged: list[StateField] = []
    for span in sorted(spans, key=lambda s: (s.offset, s.end)):
        if merged and span.offset < merged[-1].end:
            continue
        merged.append(span)
    return merged


def first_unexplained(raw: bytes, terminal_ids: list[str]) -> int | None:
    """The first offset of ``raw`` that no proven field accounts for; None
    when the fields cover the whole blob."""
    at = 0
    for span in field_spans(raw, terminal_ids):
        if span.offset > at:
            return at
        at = max(at, span.end)
    return at if at < len(raw) else None
