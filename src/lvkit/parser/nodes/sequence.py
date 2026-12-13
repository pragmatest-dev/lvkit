"""Sequence structure parsing (flat and stacked)."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from lvkit.models import SequenceFrame, SequenceKind, SequenceLocal, Tunnel

from ..constants import NODE_CLASS_TIME_SEQUENCE, TERMINAL_CLASS, TUNNEL_DCO_CLASSES
from ..models import ParsedFlatSequenceStructure
from ..utils import heap_color
from .base import (
    extract_tunnel_mapping,
    frame_inner_node_uids,
    parse_displayed_frame,
)
from .timed import timed_sequence_frames, timed_sequence_parts

# Both flat and stacked sequences enforce sequential execution.
# Flat: class="flatSequence", frames under <sequenceList>
# Stacked: class="seq", frames under <diagramList>
# Timed: class="timeSequence", frames are the ``timeFlatSequenceFrame`` elements
# nested under its diagram (see ``timed.py``)
_SEQ_CLASSES = ("flatSequence", "seq", "sequence", NODE_CLASS_TIME_SEQUENCE)

_KIND_OF_CLASS = {
    "flatSequence": SequenceKind.FLAT,
    "seq": SequenceKind.STACKED,
    "sequence": SequenceKind.STACKED,
    NODE_CLASS_TIME_SEQUENCE: SequenceKind.TIMED,
}


def extract_flat_sequences(
    root: ET.Element,
) -> list[ParsedFlatSequenceStructure]:
    """Extract sequence structures (flat and stacked).

    Both types enforce execution order:
    - Frame 0 executes first, then frame 1, etc.
    - Each frame has tunnels (seqTun, flatSeqTun) for data flow
    - flatSeqTun tunnels have a mate linking frames

    Args:
        root: XML root element

    Returns:
        List of ParsedFlatSequenceStructure with frame and tunnel info
    """
    result: list[ParsedFlatSequenceStructure] = []

    for seq_class in _SEQ_CLASSES:
        for seq_elem in root.findall(f".//*[@class='{seq_class}']"):
            seq = _extract_one_sequence(seq_elem, seq_class)
            if seq:
                result.append(seq)

    return result


def _extract_one_sequence(
    seq_elem: ET.Element,
    seq_class: str,
) -> ParsedFlatSequenceStructure | None:
    """Extract a single sequence structure."""
    seq_uid = seq_elem.get("uid")
    if not seq_uid:
        return None

    all_tunnels: list[Tunnel] = []
    frames: list[SequenceFrame] = []

    # Find the frames:
    # flatSequence uses <sequenceList> with sequenceFrame children
    # stacked seq uses <diagramList> with diag children
    # timeSequence nests its timeFlatSequenceFrame children (timed.py)
    kind = _KIND_OF_CLASS[seq_class]
    frame_elems: list[ET.Element]
    if kind is SequenceKind.TIMED:
        frame_elems = timed_sequence_frames(seq_elem)
    else:
        if kind is SequenceKind.FLAT:
            frame_container = seq_elem.find("sequenceList")
            frame_class = "sequenceFrame"
        else:
            frame_container = seq_elem.find("diagramList")
            frame_class = "diag"
        if frame_container is None:
            return None
        frame_elems = frame_container.findall(
            f"SL__arrayElement[@class='{frame_class}']"
        )

    # Also extract tunnels from the sequence's own termList (a Stacked Sequence's
    # tunnel has one inner face per frame, in frame order)
    _extract_tunnels_from_termlist(seq_elem, all_tunnels)

    for i, frame_elem in enumerate(frame_elems):
        frame_uid = frame_elem.get("uid")
        if not frame_uid:
            continue

        # Extract tunnels from frame's termList
        _extract_tunnels_from_termlist(frame_elem, all_tunnels, frame_position=i)

        # Find inner nodes from the frame's diagram
        inner_node_uids = _extract_inner_node_uids(frame_elem)

        frames.append(
            SequenceFrame(
                index=i,
                uid=frame_uid,
                inner_node_uids=inner_node_uids,
                bg_color=_frame_bg_color(frame_elem),
            )
        )

    # Only a STACKED sequence stacks its frames and remembers a displayed one;
    # a flat sequence shows every frame side by side (no single initial view).
    displayed_frame = (
        parse_displayed_frame(seq_elem, len(frames))
        if kind is SequenceKind.STACKED
        else None
    )

    return ParsedFlatSequenceStructure(
        uid=seq_uid,
        tunnels=all_tunnels,
        frames=frames,
        sequence_locals=_extract_sequence_locals(seq_elem),
        displayed_frame=displayed_frame,
        kind=kind,
        timing=(
            timed_sequence_parts(seq_elem, frame_elems)
            if kind is SequenceKind.TIMED
            else None
        ),
    )


def _extract_sequence_locals(seq_elem: ET.Element) -> list[SequenceLocal]:
    """The sequence locals of a stacked sequence (``seqLocDCOList``), in list
    order. Each entry's ``termList`` has one terminal per frame."""
    local_list = seq_elem.find("seqLocDCOList")
    if local_list is None:
        return []
    return [
        SequenceLocal(
            uid=local.get("uid") or "",
            frame_terminal_uids=[
                uid
                for t in local.findall("termList/SL__arrayElement")
                if (uid := t.get("uid"))
            ],
        )
        for local in local_list.findall("SL__arrayElement[@class='sLoc']")
    ]


def _extract_tunnels_from_termlist(
    elem: ET.Element,
    tunnels: list[Tunnel],
    frame_position: int | None = None,
) -> None:
    """Extract tunnel mappings from an element's termList. Tunnels read from a
    frame's own termList sit in that frame (``frame_position``); those of the
    sequence's own termList have one inner face per frame."""
    term_list_elem = elem.find("termList")
    if term_list_elem is None:
        return

    for term_elem in term_list_elem.findall(
        f"SL__arrayElement[@class='{TERMINAL_CLASS}']"
    ):
        dco = term_elem.find("dco")
        if dco is not None:
            dco_class = dco.get("class", "")
            if dco_class in TUNNEL_DCO_CLASSES:
                mapped = extract_tunnel_mapping(
                    dco, dco_class, per_frame=frame_position is None
                )
                if frame_position is not None:
                    mapped = [
                        t.model_copy(update={"frame_position": frame_position})
                        for t in mapped
                    ]
                tunnels.extend(mapped)


def _frame_bg_color(frame_elem: ET.Element) -> str | None:
    """A frame's own saved background fill. For a flatSequence frame
    (``sequenceFrame``), the ``<bgColor>`` lives on its NESTED ``<diag>``
    (same ``diagramList`` lookup as ``_extract_inner_node_uids``); for a
    stacked sequence, the frame element IS that diagram directly."""
    diag_list = frame_elem.find("diagramList")
    if diag_list is not None:
        diag_elem = diag_list.find("SL__arrayElement[@class='diag']")
        if diag_elem is not None:
            return heap_color(diag_elem.findtext("bgColor"))
        return None
    return heap_color(frame_elem.findtext("bgColor"))


def _extract_inner_node_uids(frame_elem: ET.Element) -> list[str]:
    """Extract inner node UIDs from a frame element.

    For flatSequence frames, the diagramList is inside the frame.
    For stacked seq, the frame IS the diagram.
    """
    inner_node_uids: list[str] = []

    # For sequenceFrame: look inside diagramList. For stacked seq diag frames:
    # the frame element IS the diagram. Either way, frame_inner_node_uids reads
    # nodeList + zPlaneList structures (so a nested flat sequence isn't orphaned).
    diag_list = frame_elem.find("diagramList")
    if diag_list is not None:
        for diag_elem in diag_list.findall("SL__arrayElement[@class='diag']"):
            inner_node_uids.extend(frame_inner_node_uids(diag_elem))
    else:
        inner_node_uids.extend(frame_inner_node_uids(frame_elem))

    return inner_node_uids
