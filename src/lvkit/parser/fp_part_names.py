"""The words a front-panel control's parts go by.

A control is made of parts, each saved with a ``partID`` (``ParsedFPPart.part_id``).
NI's public pages name no part id, so each name here is the word for a part the
renderer already identifies from the parsed heaps (``labview-binary-format.md``
"Front panel structure", and the ``*_PART_ID`` constants of
``render/front_panel/controls/``), in LabVIEW's own words for it (the Label and
Caption of a control, a Boolean's button and text, a numeric's increment and
decrement arrows, a slide's, knob's and scrollbar's moving part (``pointer``,
the one part those three controls share with the same id), ...). An id absent
from the table has no name yet and is read as ``part <n>`` (``part_word``).
"""

from __future__ import annotations

PART_NAMES: dict[int, str] = {
    2: "increment arrow",
    3: "decrement arrow",
    9: "frame",
    10: "numeric text",
    11: "text",
    12: "ring text",
    16: "label",
    17: "scale",
    21: "button",
    22: "button text",
    23: "pointer",
    28: "content area",
    39: "scrollbar",
    40: "scale tick",
    82: "caption",
    86: "thumb",
    87: "bezel",
    93: "tab row",
    100: "grid",
    119: "bevel",
    8001: "digital display",
    8002: "array index",
}


def part_word(part_id: int | None, position: int) -> str:
    """The name of the part with ``part_id`` that is the ``position``-th (from 0)
    of its holder: LabVIEW's word when the table has one, else ``part <n>``."""
    name = PART_NAMES.get(part_id) if part_id is not None else None
    return name if name is not None else f"part {position + 1}"
