"""The class a class-typed constant's default value is an instance of.

A class constant's ``DataFill`` is one ``UDClassInst`` holding ``LibName`` (the
class's qualified name, written as length-prefixed names ending in a 0 byte, the
owning libraries outermost first, then the class) and ``LibVersion`` (text).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import NamedTuple

from .data_fill import DefaultDataSpace, string_bytes


class ClassDefault(NamedTuple):
    """The class of a class constant's value and the version text stored beside
    it; ``value_class`` is None when the value names no class."""

    value_class: str | None
    version: str | None


def qualified_class_name(text: str, encoding: str = "cp1252") -> str | None:
    """A ``LibName`` as ``Lib.lvlib:Class.lvclass``. Text that is not
    length-prefixed names ending in a 0 byte is the name as stored (``LabVIEW
    Object``); empty text is None."""
    if not text:
        return None
    try:
        raw = string_bytes(text, encoding)
    except ValueError:
        return text
    parts: list[str] = []
    position = 0
    while position < len(raw) and raw[position] != 0:
        end = position + 1 + raw[position]
        if end > len(raw):
            return text
        parts.append(raw[position + 1 : end].decode(encoding, errors="replace"))
        position = end
    if position >= len(raw) or not parts:
        return text
    return ":".join(parts)


def class_default(
    space: DefaultDataSpace | None, td_offset: str | None
) -> ClassDefault | None:
    """The class default of the object whose ``tdOffset`` is ``td_offset``, or
    None when its ``DataFill`` is not a single ``UDClassInst``."""
    if space is None:
        return None
    type_id = space.type_id_of(td_offset)
    fill = space.fills.get(type_id) if type_id is not None else None
    children = list(fill) if fill is not None else []
    if len(children) != 1 or children[0].tag != "UDClassInst":
        return None
    instance: ET.Element = children[0]
    name = instance.findtext("LibName")
    version = instance.findtext("LibVersion")
    return ClassDefault(
        qualified_class_name(name or "", space.encoding),
        version.strip() if version is not None else None,
    )
