"""Timed Loop and Timed Sequence: the four data nodes each one owns.

A Timed Loop (``timeLoop``) and a Timed Sequence (``timeSequence``) own an Input
Node and an Output Node, named by the structure's ``configNode`` and
``outputNode`` tags; the Left Data Node and Right Data Node sit in a frame and
are named by ``timeDataNodeDMux`` and ``timeDataNodeMux`` (on the loop, and on
each ``timeFlatSequenceFrame``). The tags are the one holder of which node is
which; the node's own display name is localized and is never read.

A Timed Sequence is stored as ``timeSequence`` > diagram > ``timeFlatSequence``
> ``sequenceList`` > ``timeFlatSequenceFrame`` > diagram. Only the frames matter;
the diagram and ``timeFlatSequence`` are plumbing.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from lvkit.models import TimedFrameParts, TimedParts

TIMED_FRAME_CLASS = "timeFlatSequenceFrame"

_CONFIG_TAG = "configNode"
_OUTPUT_TAG = "outputNode"
_LEFT_TAG = "timeDataNodeDMux"
_RIGHT_TAG = "timeDataNodeMux"


def _tag_uid(owner: ET.Element, tag: str) -> str | None:
    child = owner.find(tag)
    return child.get("uid") if child is not None else None


def timed_loop_parts(loop_elem: ET.Element) -> TimedParts | None:
    """The four data nodes of a Timed Loop (one frame), ``None`` when the loop
    names fewer than four."""
    config = _tag_uid(loop_elem, _CONFIG_TAG)
    output = _tag_uid(loop_elem, _OUTPUT_TAG)
    left = _tag_uid(loop_elem, _LEFT_TAG)
    right = _tag_uid(loop_elem, _RIGHT_TAG)
    if None in (config, output, left, right):
        return None
    assert config and output and left and right
    return TimedParts(config, output, (TimedFrameParts(left, right),))


def timed_sequence_frames(seq_elem: ET.Element) -> list[ET.Element]:
    """The frames of a Timed Sequence, in order: the ``timeFlatSequenceFrame``
    elements under its diagram's ``timeFlatSequence``."""
    return seq_elem.findall(
        "diagramList/SL__arrayElement/zPlaneList/SL__arrayElement"
        "[@class='timeFlatSequence']/sequenceList/SL__arrayElement"
        f"[@class='{TIMED_FRAME_CLASS}']"
    )


def timed_sequence_parts(
    seq_elem: ET.Element, frames: list[ET.Element]
) -> TimedParts | None:
    """The four data nodes of a Timed Sequence with ``frames``, ``None`` when the
    sequence or one of its frames names fewer than it should."""
    config = _tag_uid(seq_elem, _CONFIG_TAG)
    output = _tag_uid(seq_elem, _OUTPUT_TAG)
    if config is None or output is None:
        return None
    parts: list[TimedFrameParts] = []
    for frame in frames:
        left = _tag_uid(frame, _LEFT_TAG)
        right = _tag_uid(frame, _RIGHT_TAG)
        if left is None or right is None:
            return None
        parts.append(TimedFrameParts(left, right))
    return TimedParts(config, output, tuple(parts))
