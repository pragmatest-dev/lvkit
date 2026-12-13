"""Reader for the names an FPGA XNode keeps in its ``<StateData>``.

``<StateData>`` is hex of big-endian fields (layout and evidence:
``docs/_internal/design/labview-binary-format.md``, "An FPGA XNode's
``<StateData>``"). A string is a u32 byte count then its bytes. Three fields
carry names:

* the **leading name**: a string at offset 0, the resource the node is bound to
  (a FIFO, Memory, Handshake or I/O Property Node);
* a **label**: a drawn text of the node, ``u32 length, 4 x u16 rect (top, left,
  bottom, right) in the node's own coordinates, u32 2, text``, then ``ff ff ff
  fe`` (a space byte may sit before it). A label whose top lies in the band of
  the node's topmost terminals (its reference terminals) is the header;
* an **item name**: a string recorded twice (the second copy may extend the
  first with a unit; an I/O item's carries a trailing ``.{GUID}``). The second
  copy is followed, within a few bytes, by ``u32 length, id``: the ``<id>`` of
  the terminal the item is for, which orders the items as the terminals are.

Every other string is read left to right without overlap, so a label's own
fields (its ``2`` followed by the first characters of its text) never read as a
string of their own.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass

_ITEM_ID_GAP = 4
_ITEM_WINDOW = 12
_INTERFACE_OPEN = b"<Interface>"
_INTERFACE_CLOSE = b"</Interface>"
_LABEL_KIND = 2
_LABEL_TAIL = b"\xff\xff\xff\xfe"
_MAX_LABEL = 255


@dataclass(frozen=True)
class StateLabel:
    """A text the node draws, at its own rectangle (top, left, bottom, right)."""

    offset: int
    end: int
    text: str
    rect: tuple[int, int, int, int]


@dataclass(frozen=True)
class StateText:
    """A length-prefixed string at ``offset``; ``end`` is just past its bytes."""

    offset: int
    end: int
    text: str
    descriptor: bool = False


def _printable_ascii(data: bytes) -> bool:
    return all(32 <= c < 127 for c in data)


def read_labels(raw: bytes) -> list[StateLabel]:
    """Every label record, in offset order."""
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
                labels.append(StateLabel(o, end, text, (top, left, bottom, right)))
                o = end
                continue
        o += 1
    return labels


def _string_at(raw: bytes, offset: int) -> StateText | None:
    """The printable UTF-8 string with a u32 count at ``offset``, or None."""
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
        return StateText(offset, end, text)
    return None


def _interface_descriptors(raw: bytes) -> list[StateText]:
    """Each ``<Interface>...</Interface>`` XML descriptor, which a container
    interface record stores with a u16 byte count (at ``offset``) before it."""
    found: list[StateText] = []
    at = raw.find(_INTERFACE_OPEN)
    while at >= 2:
        close = raw.find(_INTERFACE_CLOSE, at)
        if close < 0:
            break
        end = close + len(_INTERFACE_CLOSE)
        count = int.from_bytes(raw[at - 2 : at], "big")
        if count == end - at:
            found.append(
                StateText(at - 2, end, raw[at:end].decode("utf-8", "replace"), True)
            )
        at = raw.find(_INTERFACE_OPEN, end)
    return found


def read_texts(raw: bytes, labels: list[StateLabel]) -> list[StateText]:
    """Every length-prefixed string outside the labels, left to right, each
    one consumed before the next is looked for; an interface descriptor is one
    string."""
    texts: list[StateText] = []
    spans = {label.offset: label.end for label in labels}
    descriptors = {d.offset: d for d in _interface_descriptors(raw)}
    o = 0
    while o < len(raw) - 4:
        if o in spans:
            o = spans[o]
            continue
        if o in descriptors:
            texts.append(descriptors[o])
            o = descriptors[o].end
            continue
        found = _string_at(raw, o)
        if found is not None and not any(
            d.offset < found.end and o < d.end and o != d.offset
            for d in descriptors.values()
        ):
            texts.append(found)
            o = found.end
        else:
            o += 1
    return texts


def leading_name(raw: bytes) -> str:
    """The string at offset 0 ("" when offset 0 is not text)."""
    found = _string_at(raw, 0)
    return found.text if found is not None else ""


def header_label(
    labels: list[StateLabel], reference_band_bottom: int | None
) -> StateLabel | None:
    """The label that starts inside the band of the node's reference
    terminals (their bottom edge): the node's header. None when there is none
    or the band is unknown."""
    if reference_band_bottom is None:
        return None
    inside = [lab for lab in labels if lab.rect[0] < reference_band_bottom]
    return min(inside, key=lambda lab: lab.rect[0]) if inside else None


_GUID_SUFFIX = re.compile(r"\.\{[0-9A-Fa-f-]+\}$")


def strip_guid(name: str) -> str:
    """``"Mod4.{305F45FE-...}"`` -> ``"Mod4"``: a resource's trailing GUID is
    never shown."""
    return _GUID_SUFFIX.sub("", name)


def filtered_texts(texts: list[StateText], terminal_ids: list[str]) -> list[str]:
    """The strings that can be names. A reference terminal's record is
    ``id, protocol name, interface descriptor, container type name``: the
    last three around each descriptor are dropped, and the string before them
    when it is the ``<id>`` of one of the node's terminals."""
    dropped: set[int] = set()
    for i, text in enumerate(texts):
        if not text.descriptor:
            continue
        dropped.update(range(max(i - 1, 0), min(i + 1, len(texts) - 1) + 1))
        if i >= 2 and texts[i - 2].text in terminal_ids:
            dropped.add(i - 2)
    return [t.text for i, t in enumerate(texts) if i not in dropped]


def _recorded_name(label: StateLabel, texts: list[StateText]) -> str:
    """The resource name a header label draws: the string the blob also
    records (equal to the label, or longer when the label was shortened with
    ``...`` to fit); "" when the label has no recorded string behind it."""
    stem = label.text.strip().removesuffix("...")
    return next((t.text for t in texts if stem and t.text.startswith(stem)), "")


def _add_once(names: list[str], name: str) -> None:
    if name not in names:
        names.append(name)


def _paired_names(strings: list[str]) -> list[str]:
    """Each name recorded twice (bare, then equal or extended with a unit),
    in first-occurrence order, the longer copy kept, each name once; a string
    with no pair is metadata and skipped."""
    used = [False] * len(strings)
    names: list[str] = []
    for i, a in enumerate(strings):
        if used[i]:
            continue
        for j in range(i + 1, len(strings)):
            if used[j]:
                continue
            b = strings[j]
            if b == a or b.startswith(a):
                used[i] = used[j] = True
                _add_once(names, strip_guid(b))
                break
        else:
            if _GUID_SUFFIX.search(a):
                used[i] = True
                _add_once(names, strip_guid(a))
    return names


def _second_copies(texts: list[StateText]) -> list[StateText]:
    """The strings that repeat an earlier string (equal, or extending it)."""
    return [
        t
        for k, t in enumerate(texts)
        if any(t.text == u.text or t.text.startswith(u.text) for u in texts[:k])
    ]


def _name_for_terminal_id(
    raw: bytes, seconds: list[StateText], terminal_id: str
) -> str | None:
    """The one second-copy name followed by ``u32 len(id), id``; None when no
    string, or more than one different string, matches."""
    if not terminal_id:
        return None
    pattern = struct.pack(">I", len(terminal_id)) + terminal_id.encode()
    names = set()
    for text in seconds:
        at = raw[text.end : text.end + _ITEM_WINDOW].find(pattern)
        if 0 <= at <= _ITEM_ID_GAP:
            names.add(strip_guid(text.text))
    return names.pop() if len(names) == 1 else None


@dataclass(frozen=True)
class XNodeNames:
    """The names an XNode's ``<StateData>`` holds: the bound resource (the
    header), the strings that can be names, and the names of the rows whose
    terminals carry no name of their own, in terminal order."""

    resource_name: str
    texts: list[str]
    row_names: list[str]


def decode_names(
    raw: bytes,
    reference_band_bottom: int | None,
    unnamed_terminal_ids: list[str],
    terminal_ids: list[str],
) -> XNodeNames:
    """Decode ``raw`` by its fields (module docstring).
    ``reference_band_bottom`` is the bottom edge of the node's topmost
    terminals; ``terminal_ids`` the ``<id>`` of every terminal and
    ``unnamed_terminal_ids`` the ``<id>`` of each terminal with no
    name of its own, in termList order."""
    labels = read_labels(raw)
    texts = read_texts(raw, labels)
    leading = _string_at(raw, 0)
    header = header_label(labels, reference_band_bottom)
    if leading is not None:
        resource = strip_guid(leading.text)
    else:
        resource = _recorded_name(header, texts) if header is not None else ""
    named = [t for t in texts if leading is None or t.offset != 0]
    rows = _paired_names(filtered_texts(named, terminal_ids))
    seconds = _second_copies(texts)
    by_id = [_name_for_terminal_id(raw, seconds, i) for i in unnamed_terminal_ids]
    in_terminal_order = [n for n in by_id if n]
    if rows and sorted(in_terminal_order) == sorted(rows):
        rows = in_terminal_order
    return XNodeNames(resource, filtered_texts(texts, terminal_ids), rows)
