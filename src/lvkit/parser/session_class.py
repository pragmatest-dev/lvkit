"""The ``STR`` sections of a VI, joined to the reference controls they annotate.

``STR`` (main XML) holds one ``Section`` per session annotation; its ``Index`` is
the ``variantIndex`` of the tag part (``stdTag``) of the controls and constants
the annotation belongs to. Each section is a Variant whose ``Attributes`` are the
fields of ``SessionClass``; a section with no Variant is empty and annotates
nothing. See ``labview-binary-format.md``, "STR sections".
"""

from __future__ import annotations

import dataclasses
import xml.etree.ElementTree as ET

from ..refnum_tag import RefnumTag, RefnumTagNode
from ..session_class import SessionClass
from .models import ParsedBlockDiagram, ParsedFPControl, ParsedFrontPanel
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


def attach_session_classes(
    main_root: ET.Element,
    front_panel: ParsedFrontPanel,
    block_diagram: ParsedBlockDiagram,
) -> None:
    """Give each tag part the ``SessionClass`` its ``variantIndex`` names."""
    sessions = read_session_classes(main_root)
    if not sessions:
        return
    for control in _controls(front_panel.controls):
        control.refnum_tag = _joined(control.refnum_tag, sessions)
    for constant in block_diagram.constants:
        constant.refnum_tags = _joined_node(constant.refnum_tags, sessions)


def _joined_node(
    node: RefnumTagNode | None, sessions: dict[int, SessionClass]
) -> RefnumTagNode | None:
    if node is None:
        return None
    return RefnumTagNode(
        tag=_joined(node.tag, sessions),
        fields=tuple(_joined_node(f, sessions) or RefnumTagNode() for f in node.fields),
    )


def _joined(
    tag: RefnumTag | None, sessions: dict[int, SessionClass]
) -> RefnumTag | None:
    if tag is None or tag.variant_index not in sessions:
        return tag
    return dataclasses.replace(tag, session_class=sessions[tag.variant_index])


def _controls(controls: list[ParsedFPControl]) -> list[ParsedFPControl]:
    out: list[ParsedFPControl] = []
    for control in controls:
        out.append(control)
        out.extend(_controls(control.children))
    return out
