"""Read support for the ``BDHc`` / ``FPHc`` heaps ("binary format 3") of a
LabVIEW 8.6 / 8.x VI, which pylabview keeps as an opaque blob.

LabVIEW stores a VI's block diagram and front panel as a heap: a tree of tagged
nodes, each with attributes and an optional value (LabVIEW Wiki, "Heap storage
format": https://labviewwiki.org/wiki/Heap_storage_format). Format 2 (``BDHb`` /
``FPHb``, LabVIEW 7 and later) writes every value inline. Format 3 (``BDHc`` /
``FPHc``) splits the block into a tree and a separate data block.

Layout of an inflated block (pylabview has already inflated the zlib stream)::

    u32 content_len | tree | data | u32 data_len

``content_len`` is the offset of the trailing ``data_len`` word, and the data
occupies ``[content_len - data_len, content_len)``. The tree uses the format 2
node grammar (``pylabview.LVheap``, ``HeapVerb.parseRSRCHeap``): a two byte
command (size, has-attributes, scope, tag), an optional 4 byte tag id, an
attribute list, then the content. Two things move into the data block, consumed
in tree pre-order:

* **A uid.** Attribute ``-3`` (uid) and ``-8`` carry no inline value. A uid is
  stored as an s16 (``0x8000`` escapes to an s32) delta on one of two chains per
  heap, both starting at 0: a container node (scope 0, it has children) uses one
  chain, a leaf (scope 1) the other. ``uid = chain_last + 1 + raw``, then
  ``chain_last = uid``. Attribute ``-8`` stores nothing (``raw = 0``) on the
  node's own chain. A stored uid of 0 in a reference is the null reference.
* **A rect.** A rect leaf stores four s16 (top, left, height, width); format 2
  stores (top, left, bottom, right) inline.

Evidence the rule is complete: 816 of 816 corpus blocks decode with the data
block consumed exactly; every uid definition is unique; the ``MUID`` block equals
the largest uid over the block diagram and front panel; two VIs saved by LabVIEW
8.6 and 21.0 from one source decode to identical uids and attributes; and all
21,022 typed references resolve.

:func:`install_heap_format3` makes pylabview parse a ``BDHc`` / ``FPHc`` block
through its own ``HeapVerb`` machinery: the block is decoded here and re-encoded
as a format 2 tree stream, so it exports exactly as a ``BDHb`` / ``FPHb`` would,
under the ``_BDHb.xml`` / ``_FPHb.xml`` names the rest of lvkit reads.
"""

from __future__ import annotations

import io
import struct
import types
from dataclasses import dataclass, field
from typing import Any

import pylabview.LVblock as _lv_block  # type: ignore[import-untyped]
import pylabview.LVheap as _lv_heap  # type: ignore[import-untyped]
import pylabview.LVmisc as _lv_misc  # type: ignore[import-untyped]

_installed = False

UID_ATTRIBUTE = -3
"""The uid attribute of a heap node (format 2 stores its value inline)."""

UID_NO_VALUE_ATTRIBUTE = -8
"""A uid with no stored value: ``raw = 0`` on the node's own chain."""

_S16_ESCAPE = -0x8000
_ESCAPED_TAG = 1023
_TAG_BIAS = 31

SCOPE_OPEN = 0
SCOPE_LEAF = 1
SCOPE_CLOSE = 2

_FORMAT2_IDENT = {"BDHc": "BDHb", "FPHc": "FPHb"}
"""The format 2 block each format 3 block exports as."""

_TYPE_ID_TAGS = frozenset(_lv_heap.NODE_TYPEID_TAGS_LIST)
"""Tags whose value is a heap TypeID. Format 3 stores each as a signed delta on a
third chain (``type_id = last + 1 + raw``, from 0 for each heap). Evidence: over
the 408 corpus VIs saved by 8.6, the ids this gives are unique and cover
1..max exactly in every heap that holds one (each of them 1..N in a 21.0 twin's
format 2 heap), and in the 8.6 / 21.0 twin ``save.vi`` / ``InQueue.vi`` they equal
the twin's ids object for object up to the one object only 21.0 adds."""

_RECT_VALUE_SIZE = 6
"""Size spec of a node whose length is stored (u124) before its content."""

# Tags whose leaf stores a rect. NODE_RECT_TAGS_LIST is pylabview's own set; the
# three object fields and the four (class, tag id) pairs are the rest of the
# rects the data block holds. Evidence: with these, every one of the 816 corpus
# blocks has its data block consumed exactly (``data_len == 2 * uids + 8 * rects``).
_RECT_TAGS = frozenset(
    (
        *_lv_heap.NODE_RECT_TAGS_LIST,
        _lv_heap.OBJ_FIELD_TAGS.OF__sizeRect,
        _lv_heap.OBJ_FIELD_TAGS.OF__totalBounds,
        _lv_heap.OBJ_FIELD_TAGS.OF__srcRect,
    )
)

# (top class id, tag id) of a rect leaf whose tag id is a rect only inside that
# class: tag 0 in SubCosm (800), 4 in textHair (1), 3 in ConpaneConnection (500)
# and 87 in tabArray (200).
_RECT_CLASS_TAGS = frozenset(
    {
        (_lv_heap.SL_CLASS_TAGS.SL__SubCosm.value, 0),
        (_lv_heap.SL_CLASS_TAGS.SL__textHair.value, 4),
        (_lv_heap.SL_CLASS_TAGS.SL__ConpaneConnection.value, 3),
        (_lv_heap.SL_CLASS_TAGS.SL__tabArray.value, 87),
    }
)


@dataclass
class HeapNode:
    """One node of a heap tree.

    ``attributes`` keeps the attribute order of the tree; a uid whose value the
    data block holds reads ``None`` until :func:`_fill_data` sets it.
    """

    tag_id: int
    scope: int
    size: int
    attributes: dict[int, int | None]
    content: bytes
    parent: HeapNode | None = field(default=None, repr=False)
    tag_enum: Any = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.tag_enum = _lv_heap.tagIdToEnum(self.tag_id, self.parent)

    @property
    def attribs(self) -> dict[int, int | None]:
        """The attribute map pylabview's class lookup reads."""
        return self.attributes

    @property
    def uid(self) -> int | None:
        return self.attributes.get(UID_ATTRIBUTE)


class _Reader:
    """Variable-width field reads shared with pylabview (``LVmisc``)."""

    def __init__(self, data: bytes, pos: int = 0) -> None:
        self.data = data
        self.pos = pos

    def read(self, count: int) -> bytes:
        chunk = self.data[self.pos : self.pos + count]
        if len(chunk) != count:
            raise ValueError("heap block ends inside a node")
        self.pos += count
        return chunk

    def u124(self) -> int:
        first = self.read(1)[0]
        if first == 255:
            return int.from_bytes(self.read(2), "big")
        if first == 254:
            return int.from_bytes(self.read(4), "big")
        return first

    def s124(self) -> int:
        first = int.from_bytes(self.read(1), "big", signed=True)
        if first == -128:
            return int.from_bytes(self.read(2), "big", signed=True)
        if first == -127:
            return int.from_bytes(self.read(4), "big", signed=True)
        return first

    def s24(self) -> int:
        value = int.from_bytes(self.read(2), "big", signed=True)
        if value == _S16_ESCAPE:
            return int.from_bytes(self.read(4), "big", signed=True)
        return value


def _read_tree(tree: bytes) -> list[HeapNode]:
    """The nodes of a format 3 tree, uids still unset (``None``)."""
    reader = _Reader(tree)
    nodes: list[HeapNode] = []
    open_nodes: list[HeapNode] = []
    while reader.pos < len(tree):
        first, second = reader.read(2)
        size = (first >> 5) & 7
        has_attributes = (first >> 4) & 1
        scope = (first >> 2) & 3
        raw_tag = second | ((first & 3) << 8)
        if raw_tag == _ESCAPED_TAG:
            tag_id = int.from_bytes(reader.read(4), "big", signed=True)
        else:
            tag_id = raw_tag - _TAG_BIAS
        attributes: dict[int, int | None] = {}
        if has_attributes:
            for _ in range(reader.u124()):
                attribute = reader.s124()
                if attribute in (UID_ATTRIBUTE, UID_NO_VALUE_ATTRIBUTE):
                    attributes[attribute] = None
                else:
                    attributes[attribute] = reader.s24()
        if size in (0, 7):
            content = b""
        elif size <= 4:
            content = reader.read(size)
        elif size == _RECT_VALUE_SIZE:
            content = reader.read(reader.u124())
        else:
            raise ValueError(f"heap node has size spec {size}")
        node = HeapNode(
            tag_id,
            scope,
            size,
            attributes,
            content,
            open_nodes[-1] if open_nodes else None,
        )
        nodes.append(node)
        if scope == SCOPE_OPEN:
            open_nodes.append(node)
        elif scope == SCOPE_CLOSE:
            open_nodes.pop()
    return nodes


def _is_rect_leaf(node: HeapNode) -> bool:
    if node.size != 0 or node.scope != SCOPE_LEAF:
        return False
    if node.tag_enum in _RECT_TAGS:
        return True
    top_class = _lv_heap.parentTopClassEn(node)
    return (getattr(top_class, "value", top_class), node.tag_id) in _RECT_CLASS_TAGS


def _fill_data(nodes: list[HeapNode], data: bytes) -> None:
    """Set every uid and rect from the data block, in tree pre-order."""
    reader = _Reader(data)
    chain_last = {SCOPE_OPEN: 0, SCOPE_LEAF: 0}
    for node in nodes:
        chain = SCOPE_OPEN if node.scope == SCOPE_OPEN else SCOPE_LEAF
        attributes: dict[int, int | None] = {}
        for attribute, value in node.attributes.items():
            if attribute == UID_ATTRIBUTE:
                chain_last[chain] += 1 + reader.s24()
                attributes[UID_ATTRIBUTE] = chain_last[chain]
            elif attribute == UID_NO_VALUE_ATTRIBUTE:
                chain_last[chain] += 1
                attributes[UID_ATTRIBUTE] = chain_last[chain]
            else:
                attributes[attribute] = value
        node.attributes = attributes
        if _is_rect_leaf(node):
            top, left, height, width = struct.unpack(">4h", reader.read(8))
            node.content = struct.pack(">4h", top, left, top + height, left + width)
            node.size = _RECT_VALUE_SIZE
    if reader.pos != len(data):
        raise ValueError("heap data block not fully consumed")


def _fill_type_ids(nodes: list[HeapNode]) -> None:
    """Replace each TypeID delta by the TypeID, stored as format 2 stores it
    (a signed big-endian integer of the fewest bytes)."""
    last = 0
    for node in nodes:
        if node.tag_enum not in _TYPE_ID_TAGS:
            continue
        last += 1 + int.from_bytes(node.content, "big", signed=True)
        width = max(1, (last.bit_length() + 8) // 8)
        node.content = last.to_bytes(width, "big", signed=True)
        node.size = width


def decode_heap_format3(block: bytes) -> list[HeapNode]:
    """Decode an inflated ``BDHc`` / ``FPHc`` block into its nodes, uids and
    rects filled in."""
    content_len = int.from_bytes(block[:4], "big")
    data_len = int.from_bytes(block[content_len : content_len + 4], "big")
    data_start = content_len - data_len
    nodes = _read_tree(block[4:data_start])
    _fill_type_ids(nodes)
    _fill_data(nodes, block[data_start:content_len])
    return nodes


def _u124(value: int) -> bytes:
    if value < 255:
        return bytes([value])
    if value < 65536:
        return b"\xff" + value.to_bytes(2, "big")
    return b"\xfe" + value.to_bytes(4, "big")


def _s124(value: int) -> bytes:
    if -127 <= value <= 127:
        return value.to_bytes(1, "big", signed=True)
    if -32768 <= value <= 32767:
        return b"\x80" + value.to_bytes(2, "big", signed=True)
    return b"\x81" + value.to_bytes(4, "big", signed=True)


def _s24(value: int) -> bytes:
    if -32767 <= value <= 32767:
        return value.to_bytes(2, "big", signed=True)
    return b"\x80\x00" + value.to_bytes(4, "big", signed=True)


def _encode_node(node: HeapNode) -> bytes:
    raw_tag = node.tag_id + _TAG_BIAS
    escaped = not 0 <= raw_tag < _ESCAPED_TAG
    if escaped:
        raw_tag = _ESCAPED_TAG
    size = node.size
    if size == _RECT_VALUE_SIZE and len(node.content) <= 4:
        size = len(node.content)
    first = (
        (size << 5)
        | ((1 if node.attributes else 0) << 4)
        | (node.scope << 2)
        | (raw_tag >> 8)
    )
    out = io.BytesIO()
    out.write(bytes([first, raw_tag & 255]))
    if escaped:
        out.write(node.tag_id.to_bytes(4, "big", signed=True))
    if node.attributes:
        out.write(_u124(len(node.attributes)))
        for attribute, value in node.attributes.items():
            if value is None:
                raise ValueError("heap node attribute has no value")
            out.write(_s124(attribute) + _s24(value))
    if size == _RECT_VALUE_SIZE:
        out.write(_u124(len(node.content)) + node.content)
    elif 1 <= size <= 4:
        out.write(node.content)
    return out.getvalue()


def encode_heap_format2(nodes: list[HeapNode]) -> bytes:
    """The nodes as a format 2 (``BDHb`` / ``FPHb``) tree stream: a u32 length,
    then the nodes."""
    body = b"".join(_encode_node(node) for node in nodes)
    return len(body).to_bytes(4, "big") + body


def heap_format3_to_format2(block: bytes) -> bytes:
    """An inflated ``BDHc`` / ``FPHc`` block as the format 2 stream pylabview's
    ``HeapVerb`` reads."""
    return encode_heap_format2(decode_heap_format3(block))


def _copy_of(function: Any) -> Any:
    """A copy of ``function`` that can carry its own ``__wrapped__``, so the
    pylabview method it stands in for is never modified."""
    return types.FunctionType(
        function.__code__,
        function.__globals__,
        function.__name__,
        function.__defaults__,
        function.__closure__,
    )


def install_heap_format3() -> None:
    """Teach pylabview the ``BDHc`` / ``FPHc`` heaps. Idempotent.

    ``HeapVerc`` takes ``HeapVerb``'s section, node and export code, parses a
    block by decoding it into format 2 first, and names its XML ``_BDHb`` /
    ``_FPHb`` so the extractor finds it where it finds a format 2 heap.
    """
    global _installed
    if _installed:
        return

    verb = _lv_block.HeapVerb
    verc = _lv_block.HeapVerc
    for name in (
        "getTopClassEn",
        "getTopParentNode",
        "parseRSRCHeap",
        "exportXMLSectionData",
    ):
        original = getattr(verc, name, None)
        copy = _copy_of(getattr(verb, name))
        if original is not None:
            copy.__wrapped__ = original  # type: ignore[attr-defined]
        setattr(verc, name, copy)

    _orig_create = verc.createSection

    def _create(self: Any) -> Any:
        section: Any = _orig_create(self)
        section.objects = []
        return section

    _create.__wrapped__ = _orig_create  # type: ignore[attr-defined]
    verc.createSection = _create

    _orig_parse = verc.parseRSRCSectionData

    def _parse(self: Any, section_num: int, bldata: Any) -> None:
        raw = bldata.read()
        try:
            converted = heap_format3_to_format2(raw)
            verb.parseRSRCSectionData(self, section_num, io.BytesIO(converted))
        except Exception as exc:  # noqa: BLE001 -- any bad block falls back
            _lv_misc.eprint(
                f"{self.vi.src_fname}: Warning: Block {self.ident} section "
                f"{section_num} could not be decoded as a binary format 3 heap: "
                f"{exc}; its diagram is not read"
            )
            _orig_parse(self, section_num, io.BytesIO(raw))
            # Raw storage writes no ``_BDHb.xml`` / ``_FPHb.xml``, so the extractor
            # reports the VI as unreadable through its one problem reporter.
            self.sections[section_num].storage_format = "raw"

    _parse.__wrapped__ = _orig_parse  # type: ignore[attr-defined]
    verc.parseRSRCSectionData = _parse

    _orig_files_base = verc.exportFilesBase

    def _files_base(self: Any, snum: int, section: Any) -> str:
        base = _orig_files_base(self, snum, section)
        ident = _lv_misc.getPrettyStrFromRsrcType(self.ident)
        return base.removesuffix(ident) + _FORMAT2_IDENT[ident]

    _files_base.__wrapped__ = _orig_files_base  # type: ignore[attr-defined]
    verc.exportFilesBase = _files_base

    _installed = True
