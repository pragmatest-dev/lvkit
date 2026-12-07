"""The ``STR`` sections of a VI, by the index a reference control names them with.

``STR`` (main XML) holds one ``Section`` per session annotation; its ``Index`` is
the ``variantIndex`` of the tag part (``stdTag``) of the controls and constants
the annotation belongs to (``refnum_tag_reader`` joins them as it reads a tag).
Each section is a Variant whose ``Attributes`` are the fields of ``SessionClass``;
a section with no Variant is empty and annotates nothing. See
``labview-binary-format.md``, "STR sections".
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from ..session_class import SessionClass
from .utils import int_or_none

_TEXT_ATTRIBUTES = {
    "typeClass": "type_class",
    "classString": "class_string",
    "subTypeClass": "sub_type_class",
    "device": "device",
}
_NUMBER_ATTRIBUTES = {
    "displayFilter": "display_filter",
    "isRTContext": "is_rt_context",
    "projectFilter": "project_filter",
}


def read_session_classes(main_root: ET.Element) -> dict[int, SessionClass]:
    """Each non-empty ``STR`` section by its ``Index``."""
    found: dict[int, SessionClass] = {}
    for section in main_root.findall("STR/Section"):
        index = int_or_none(section.get("Index"))
        variant = section.find("LVVariant")
        if index is not None and variant is not None:
            found[index] = _session_class(variant)
    return found


def _session_class(variant: ET.Element) -> SessionClass:
    texts: dict[str, str] = {}
    numbers: dict[str, int] = {}
    other: list[tuple[str, str]] = []
    for attribute in variant.findall("Attributes/LVVariant"):
        name = attribute.get("Name", "")
        fill = attribute.find("DataFill")
        text = "".join(fill.itertext()).strip() if fill is not None else ""
        if name in _TEXT_ATTRIBUTES:
            texts[_TEXT_ATTRIBUTES[name]] = text
        elif name in _NUMBER_ATTRIBUTES and (number := int_or_none(text)) is not None:
            numbers[_NUMBER_ATTRIBUTES[name]] = number
        else:
            other.append((name, text))
    return SessionClass(
        type_class=texts.get("type_class"),
        display_filter=numbers.get("display_filter"),
        class_string=texts.get("class_string"),
        sub_type_class=texts.get("sub_type_class"),
        is_rt_context=numbers.get("is_rt_context"),
        project_filter=numbers.get("project_filter"),
        device=texts.get("device"),
        other=tuple(other),
    )
