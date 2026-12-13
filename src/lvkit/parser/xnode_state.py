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
  binds a name to one of the node's terminal ids names that terminal;
* a **resource record** (VI-Defined Memory, Register and FIFO Configuration):
  the constant bytes ``45 ff 45 ff 7d ff 01 ff``, once in the blob, then the
  resource's name as a string; read only when the saved value of the node's
  own terminal, or a second copy in the blob, records the same name;
* an **item list**: ``u32 K`` then K items, each its name, its type and the
  same name again, the next item starting where the copy ends. K is the
  number of terminals whose ``<id>`` is a decimal ordinal and item i is the
  terminal whose ``<id>`` is the decimal i. A node with no interface
  descriptor (an Invoke Method) has one item more, and the first is its method:
  the leading string. A Method node's method is a string at offset 8 (a u8
  length), then its copy as a counted string, that the interface lists as a
  method.

Anything else stays unread: ``field_spans`` lists the bytes the fields above
account for, and ``first_unexplained`` the first byte they do not.
"""

from __future__ import annotations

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
_RESOURCE_MARKER = bytes.fromhex("45ff45ff7dff01ff")
_MAX_ITEMS = 64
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


_GUID_SUFFIX_LENGTH = 39
_GUID_HYPHENS = (8, 13, 18, 23)
_HEX_DIGITS = frozenset("0123456789ABCDEFabcdef")


def strip_guid(name: str) -> str:
    """``"Mod4.{305F45FE-...}"`` -> ``"Mod4"``: a resource's trailing GUID is
    never shown. The GUID is the last 39 characters of the name: ``.{``, 36
    characters (hex digits, hyphens at 8, 13, 18 and 23) and ``}``; a name
    that does not end so is returned whole."""
    tail = name[-_GUID_SUFFIX_LENGTH:]
    guid = tail[2:-1]
    if (
        len(tail) == _GUID_SUFFIX_LENGTH
        and tail.startswith(".{")
        and tail.endswith("}")
        and all(
            (c == "-") if i in _GUID_HYPHENS else (c in _HEX_DIGITS)
            for i, c in enumerate(guid)
        )
    ):
        return name[:-_GUID_SUFFIX_LENGTH]
    return name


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


def _resource_record(
    raw: bytes, saved_values: list[bytes]
) -> tuple[int, int, str] | None:
    """The resource record: ``(offset, end, name)`` from the marker to the end
    of the name. The marker must occur once and a printable counted string
    follow it; the name counts when a saved value of the node's own terminals
    is that string (``u32 length, name``) or the blob records it a second
    time."""
    if raw.count(_RESOURCE_MARKER) != 1:
        return None
    at = raw.index(_RESOURCE_MARKER)
    found = _string_at(raw, at + len(_RESOURCE_MARKER))
    if found is None:
        return None
    name = found[0]
    counted = struct.pack(">I", len(name.encode())) + name.encode()
    if counted in saved_values or raw.count(name.encode()) > 1:
        return at, found[1], name
    return None


def declared_name(raw: bytes, saved_values: list[bytes]) -> str:
    """The resource name of a resource record, without its GUID; "" when
    there is none."""
    record = _resource_record(raw, saved_values)
    return strip_guid(record[2]) if record is not None else ""


def _counted_ascii(raw: bytes, offset: int) -> tuple[bytes, int] | None:
    """The printable ASCII string of 2 to 120 bytes with a u32 count at
    ``offset`` (its text with the count, and the offset just past it)."""
    if offset < 0 or offset + 4 > len(raw):
        return None
    n = int.from_bytes(raw[offset : offset + 4], "big")
    end = offset + 4 + n
    if not 2 <= n <= 120 or end > len(raw):
        return None
    if not _printable_ascii(raw[offset + 4 : end]):
        return None
    return raw[offset : end], end


@dataclass(frozen=True)
class ItemList:
    """An item list: the item names, and the spans of its count word and of
    each name copy (the type between the copies is not read)."""

    names: list[str]
    spans: list[tuple[int, int]]


def _item_lists(raw: bytes, count: int) -> list[ItemList]:
    """Every place in ``raw`` that holds an item list of ``count`` items: a
    ``u32 count`` then, per item, a counted name and, later, the same counted
    name again, the next item starting right after that copy. The type between
    the two copies is not read: the copy is the first later occurrence of the
    counted name, and the chain (every next item a counted string starting at
    the copy's end, ``count`` items) is what bounds it."""
    found: list[ItemList] = []
    if not 1 <= count <= _MAX_ITEMS:
        return found
    for start in range(4, len(raw) - 4):
        if int.from_bytes(raw[start - 4 : start], "big") != count:
            continue
        names: list[str] = []
        spans = [(start - 4, start)]
        at = start
        for _ in range(count):
            head = _counted_ascii(raw, at)
            if head is None:
                break
            copy = raw.find(head[0], head[1])
            if copy < 0:
                break
            names.append(head[0][4:].decode("ascii"))
            spans += [(at, head[1]), (copy, copy + len(head[0]))]
            at = copy + len(head[0])
        else:
            found.append(ItemList(names, spans))
    return found


def _ordinal_count(terminal_ids: list[str]) -> int:
    """The number of terminals whose ``<id>`` is a decimal ordinal."""
    ids = set(terminal_ids)
    return len({str(i) for i in range(len(ids))} & ids)


def _ordinal_list(raw: bytes, terminal_ids: list[str]) -> ItemList | None:
    """The item list whose K is the number of terminals with an ordinal
    ``<id>``; None unless exactly one place in the blob holds one."""
    found = _item_lists(raw, _ordinal_count(terminal_ids))
    return found[0] if len(found) == 1 else None


def item_list(raw: bytes, terminal_ids: list[str]) -> list[str]:
    """The names of the ordinal item list (module docstring), without their
    GUID; [] when there is none."""
    found = _ordinal_list(raw, terminal_ids)
    return [strip_guid(n) for n in found.names] if found is not None else []


def _method_list(raw: bytes, terminal_ids: list[str]) -> ItemList | None:
    """For a node with no interface descriptor (an Invoke Method): the one item
    list that holds one item more than the node has ordinal terminals and whose
    first item is the leading string."""
    lead = leading_name(raw)
    if not lead or interface_descriptors(raw):
        return None
    found = _item_lists(raw, _ordinal_count(terminal_ids) + 1)
    return found[0] if len(found) == 1 and found[0].names[0] == lead else None


def listed_method(raw: bytes, terminal_ids: list[str]) -> str:
    """The method of a node with no interface descriptor (an Invoke Method):
    the leading string, when ``_method_list`` finds its list."""
    return leading_name(raw) if _method_list(raw, terminal_ids) else ""


def _method_record(raw: bytes) -> tuple[int, str] | None:
    """An FPGA I/O Method node's method: 8 zero bytes, the name as a u8 length
    and text, then the same name as a counted string, that the interface
    descriptor lists as a method. ``(end offset, name)``."""
    if len(raw) < 9 or raw[:8] != bytes(8):
        return None
    n = raw[8]
    name = raw[9 : 9 + n]
    copy = struct.pack(">I", n) + name
    if n < 2 or not _printable_ascii(name) or raw[9 + n : 9 + n + len(copy)] != copy:
        return None
    for _, _, xml in interface_descriptors(raw):
        try:
            root = ET.fromstring(xml)
        except ET.ParseError:
            continue
        if name.decode("ascii") in {
            m.get("name") for m in root.findall("./MethodSet/Method")
        }:
            return 9 + n + len(copy), name.decode("ascii")
    return None


def method_item(raw: bytes) -> str:
    """The method of an FPGA I/O Method node (``_method_record``); "" when the
    blob has none."""
    record = _method_record(raw)
    return record[1] if record is not None else ""


@dataclass(frozen=True)
class XNodeNames:
    """What an XNode's ``<StateData>`` proves: the bound resource (the
    header), the method the node performs, and the name each terminal's item
    record gives it (``terminal_names``, one per terminal id given, in order,
    "" where no record binds it)."""

    resource_name: str
    method_name: str
    terminal_names: list[str]


def decode_names(
    raw: bytes, terminal_ids: list[str], saved_values: list[bytes] | None = None
) -> XNodeNames:
    """Decode ``raw`` by its fields (module docstring). ``terminal_ids`` is the
    ``<id>`` of every terminal of the node, in termList order;
    ``saved_values`` the saved values of its terminals."""
    records = item_records(raw, terminal_ids)
    listed = item_list(raw, terminal_ids)
    names = [
        bound_name(records, i)
        or (listed[int(i)] if i.isdecimal() and int(i) < len(listed) else "")
        for i in terminal_ids
    ]
    method = selected_method(raw, terminal_ids) or method_item(raw)
    if not method and _method_list(raw, terminal_ids) is not None:
        # The leading string is the method, not a bound resource.
        return XNodeNames("", leading_name(raw), names)
    resource = strip_guid(leading_name(raw)) or declared_name(raw, saved_values or [])
    return XNodeNames(resource, method, names)


def field_spans(
    raw: bytes, terminal_ids: list[str], saved_values: list[bytes] | None = None
) -> list[StateField]:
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
    resource = _resource_record(raw, saved_values or [])
    if resource is not None:
        spans.append(StateField(resource[0], resource[1], "resource record"))
    method_record = _method_record(raw)
    if method_record is not None:
        spans.append(StateField(8, method_record[0], "method name"))
    for listed in (_ordinal_list(raw, terminal_ids), _method_list(raw, terminal_ids)):
        if listed is not None:
            spans.extend(StateField(a, b, "item list") for a, b in listed.spans)
    merged: list[StateField] = []
    for span in sorted(spans, key=lambda s: (s.offset, s.end)):
        if merged and span.offset < merged[-1].end:
            continue
        merged.append(span)
    return merged


def first_unexplained(
    raw: bytes, terminal_ids: list[str], saved_values: list[bytes] | None = None
) -> int | None:
    """The first offset of ``raw`` that no proven field accounts for; None
    when the fields cover the whole blob."""
    at = 0
    for span in field_spans(raw, terminal_ids, saved_values):
        if span.offset > at:
            return at
        at = max(at, span.end)
    return at if at < len(raw) else None
