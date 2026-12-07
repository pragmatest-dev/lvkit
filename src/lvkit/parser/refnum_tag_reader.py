"""A reference control's tag part (``stdTag``), from its ``stdRefNum`` element.

The ``stdRefNum`` ``partsList`` holds a part of class ``stdTag`` (part id 8017)
whose own fields are ``tagType``, ``variantIndex``, ``tagDLLPath`` (a ``PTH0``
path as hex, empty for none) and ``tagDLLName`` (a quoted string, ``[NULL]`` for
none). ``variantIndex`` is a number of this VI's file: the ``Index`` of the ``STR``
section that annotates the session, so the reader resolves it to that section's
``SessionClass`` and keeps only the annotation. See ``labview-binary-format.md``,
"A reference control's tag part".
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Mapping

from ..path_value import format_path
from ..refnum_tag import RefnumTag, RefnumTagNode
from ..session_class import SessionClass
from .fp_heap_type import _direct_fields, _wrapped_control
from .fp_starting_properties import string_text
from .metadata import _decode_pth0_components, pth0_path_type
from .utils import int_or_none

_NULL_NAME = "[NULL]"
_PTH0 = b"PTH0"
_PTH0_HEADER = 12  # tag, length, path type, component count


def read_refnum_tag(
    ctrl: ET.Element, sessions: Mapping[int, SessionClass] | None = None
) -> RefnumTag | None:
    """The tag part of a ``stdRefNum`` element, or None when it has none.
    ``sessions`` are the VI's session annotations by ``STR`` section index; the
    tag takes the one its ``variantIndex`` names, none when it names no section."""
    tag = ctrl.find("partsList/SL__arrayElement[@class='stdTag']")
    if tag is None:
        return None
    name = (tag.findtext("tagDLLName") or "").strip()
    return RefnumTag(
        tag_code=int_or_none(tag.findtext("tagType")),
        dll_name=None if name in ("", _NULL_NAME) else string_text(name),
        dll_path=_dll_path(tag.findtext("tagDLLPath")),
        session_class=_session(tag, sessions),
    )


def _session(
    tag: ET.Element, sessions: Mapping[int, SessionClass] | None
) -> SessionClass | None:
    index = int_or_none(tag.findtext("variantIndex"))
    return None if index is None or not sessions else sessions.get(index)


def read_refnum_tag_node(
    ddo: ET.Element | None, sessions: Mapping[int, SessionClass] | None = None
) -> RefnumTagNode | None:
    """The tag parts of a constant's display ``ddo``, shaped like its type: a
    ``stdRefNum``'s own tag, an array's element's node, a cluster's one node per
    field (a ``typeDef`` is unwrapped first). None when the object holds no tag."""
    if ddo is not None and ddo.get("class") == "typeDef":
        ddo = _wrapped_control(ddo)
    if ddo is None:
        return None
    cls = ddo.get("class")
    if cls == "stdRefNum":
        tag = read_refnum_tag(ddo, sessions)
        return RefnumTagNode(tag=tag) if tag is not None else None
    if cls == "indArr":
        return read_refnum_tag_node(ddo.find("ddo"), sessions)
    if cls == "stdClust":
        fields = tuple(
            read_refnum_tag_node(field, sessions) or RefnumTagNode()
            for field in _direct_fields(ddo)
        )
        if any(f.tag is not None or f.fields for f in fields):
            return RefnumTagNode(fields=fields)
    return None


def _dll_path(text: str | None) -> str | None:
    """The path text of a ``PTH0`` hex record; None when empty or not a path."""
    try:
        raw = bytes.fromhex((text or "").strip())
    except ValueError:
        return None
    if not raw.startswith(_PTH0) or len(raw) < _PTH0_HEADER:
        return None
    components, _ = _decode_pth0_components(raw, 0, len(raw))
    return format_path(pth0_path_type(raw, 0), components)
