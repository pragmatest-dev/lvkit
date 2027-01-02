"""An XNode is one node on the block diagram.

It stores the diagram that implements it (its own Format String, case structure,
labels, wires, ...) in a ``diagramList`` of its own, which is not part of the VI's
diagram. That list is taken out when a diagram is read, before anything looks for
nodes, structures, wires, labels or positions, so no reader finds what is inside.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from .constants import OPAQUE_NODE_CLASSES


def drop_xnode_interiors(root: ET.Element) -> None:
    """Take the implementation diagram out of every XNode under ``root``, in place.
    The XNode's own terminals, label, state and bounds stay."""
    xnodes = [e for e in root.iter() if e.get("class") in OPAQUE_NODE_CLASSES]
    for xnode in xnodes:
        for interior in xnode.findall("diagramList"):
            xnode.remove(interior)
