"""The class each Property Node row reads from, as a type.

A row's first step stores ``omidTypeDesc``, the type of the object the row starts
at: a VoidBlock around the reference type of that object's class. The type is the
VoidBlock's child, found in the VI's type table.
"""

from __future__ import annotations

import re

from ..models import LVType
from .node_types import ParsedNode, PropertyNode
from .type_mapping import TypeMap

_TYPE_ID = re.compile(r"TypeID\((\d+)\)")


def resolve_property_class_types(
    nodes: list[ParsedNode], type_map: dict[int, LVType] | None
) -> None:
    """Set ``class_type`` on the first step of every Property Node row, in place."""
    if not isinstance(type_map, TypeMap):
        return
    for node in nodes:
        if not isinstance(node, PropertyNode):
            continue
        for row in node.properties:
            if not row.segments:
                continue
            first = row.segments[0]
            found = _TYPE_ID.match(first.omid_type_desc or "")
            if found is not None:
                first.class_type = type_map.containers.get(int(found.group(1)))
