"""Event structure parsing.

An Event Structure (heap ``class="eventStruct"``) is structurally close to a
case structure: one frame ("diag") per registered event, a selector-style
navigator at the top (``[N] EventName``), and border tunnels threading data
through every frame. This module mirrors ``case.py``'s frame/tunnel
extraction shape.

Frame labels: LabVIEW stores a real, faithful label for only ONE frame — the
one it last displayed in the editor (heap ``selString``/``textRec``/``text``,
keyed by the heap's own ``dIdx``). Every OTHER frame's label is RECONSTRUCTED
(task #75 follow-up) from that frame's ``EventSpec`` entry
(``EventNodeEvents/SL__arrayElement[@class='EventSpec']``, keyed by
``diagramIdx``): ``ddoUID`` names the source control — resolved to its
caption via the FRONT-PANEL heap (``ddo[@uid=...]``, same
``extract_label``-on-a-``ddo`` lookup ``vi.py`` already uses for front-panel
control names) — and ``type`` is the event-type code, matched against
``CONFIRMED_EVENT_TYPES`` (a short, clean-room-verified table; an
unconfirmed code is surfaced as an explicit ``<unknown event 0x...>``
sentinel, never guessed at, see ``_format_event_source``). LabVIEW's
own convention BAKES the bracketed index into the label text itself
(``" [3] "copyrights": Value Change "``), so the displayed frame's faithful
label and every reconstructed label share the same visual shape — the
displayed frame's own heap text is left untouched and used as a
cross-check (see ``_resolve_frame_labels``).

Border tunnels: FOUR dco classes carry data across the structure boundary,
ALL using the identical per-frame-array shape as a case's ``selTun``
(``[frame0_inner, frame1_inner, ..., outer_self]`` — see
``base.py::extract_tunnel_mapping``, which self-selects on element count and
already handles this shape generically):

- ``eventTimeOut`` — the timeout-value input (top-left ⏱).
- ``eventDynDCO`` (appears twice, an ``otherSide``-linked pair) — the
  dynamic-event registration refnum passing through top+bottom (green
  terminals in LabVIEW).
- ``selTun`` — an ordinary output tunnel (e.g. a loop's "stop" boolean
  threaded out through every frame).

The Event Data Node / Event Filter Node (heap class ``eventDataNode`` for
BOTH — distinguished only by which per-frame list references the uid,
``dataNodeList``/``filterNodeList`` on the ``eventStruct`` element, not by a
separate XML class) are NOT tunnels — they're ordinary Bundle/Unbundle-By-
Name-shaped nodes (``nmxDCO`` field terminals, ``dcoAgg``/``dcoList``)
sitting in the frame's own diagram, parsed by ``_EventDataNodeHandler``
(node_types.py, a thin ``NMuxHandler`` subclass). This module only needs to
fold their uids into the frame's ``inner_node_uids`` so the graph layer
parents/frame-stamps them like any other frame-owned node — see
``_frame_extra_node_uids``.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from lvkit.event_source import (
    REG_FLAG_LOCK_PANEL,
    REG_FLAGS_MASK,
    EventSourceKind,
)
from lvkit.models import EventFrame, FrameEvent, Tunnel

from ..constants import (
    FP_TERMINAL_CLASS,
    NODE_CLASS_SHIFT_REG,
    TUNNEL_CLASS_EVENT_DYNAMIC,
    TUNNEL_CLASS_EVENT_TIMEOUT,
)
from ..fp_heap_type import fpdco_ddo, typedef_instance_of
from ..models import ParsedEventStructure
from ..utils import clean_labview_string, extract_label, heap_color
from ..xml_trees import parsed_xml
from .base import (
    extract_tunnel_mapping,
    frame_inner_node_uids,
    parse_displayed_frame,
)

# dco classes on an eventStruct's OWN termList that carry data across the
# structure boundary. All four share the SAME per-frame-array shape as a
# case's selTun (see extract_tunnel_mapping) — no per-class branching needed.
EVENT_TUNNEL_DCO_CLASSES = (
    "selTun",
    TUNNEL_CLASS_EVENT_DYNAMIC,
    TUNNEL_CLASS_EVENT_TIMEOUT,
)

# The heap class an eventStruct frame's data/filter node uses — shared by
# BOTH the Event Data Node and the Event Filter Node (see module docstring).
_EVENT_DATA_NODE_CLASS = "eventDataNode"

# The ``EventSpec.type`` of a User Event (a dynamic event: ``source`` 1).
USER_EVENT_TYPE_CODE = 1000
# What a frame label says of an event whose control is known and whose type the
# file does not record (a structure saved before LabVIEW 10).
EVENT_TYPE_NOT_RECORDED = "<event type not recorded in the file>"
# What a frame label says of a frame whose event the file does not record at all.
EVENT_NOT_RECORDED = "<event not recorded in the file>"
_USER_EVENT_TYPE_NAME = "User Event"

# EventSpec.type codes confirmed clean-room by cross-checking the
# reconstructed label against the displayed frame's own faithful heap text
# (VI Tester About.vi — see module docstring). Add an entry here ONLY once
# confirmed the same way; an unconfirmed/unmapped code is never guessed at —
# ``_format_event_source`` just omits the event-type name for it. Each later
# entry names a sample-corpus VI whose DISPLAYED frame carries that code and
# names the event in its own heap text (pinned by
# ``tests/test_event_parser.py::test_confirmed_type_matches_displayed_frame``).
CONFIRMED_EVENT_TYPES: dict[int, str] = {
    1073741826: "Value Change",
    1073741825: "Timeout",
    # 0x40000005 -- JKI-VI-Tester "Graphical Test Runner - Main UI - .vi":
    # "[12] Menu Selection (User)"
    1073741829: "Menu Selection (User)",
    # 0x40000008 -- ni-labview-icon-editor "lv_icon.vi": '[3] "Pane": Mouse Up'
    1073741832: "Mouse Up",
    # 0x40000012 -- ni-labview-icon-editor "Buffer for lossless tracking.vi":
    # "[1] <Preview>, <Terminals>: Mouse Down"
    1073741842: "Mouse Down",
    # 0x4000001A -- ni-labview-icon-editor "Keep IE in Memory.vi":
    # "[0] Application Instance Close"
    1073741850: "Application Instance Close",
    # 0x80000003 (a filter event) -- configurable-af-example "Test Launcher AF
    # Configurable.vi": "[2] Panel Close?" (and 20 more corpus VIs)
    -2147483645: "Panel Close?",
    # The codes below are named by the public LabVIEW Wiki class pages
    # (Control, VI, Application, Pane, MulticolumnListbox, WaveformGraph,
    # IntensityGraph and TreeControl class, "Events" tables), which
    # list each code in decimal; a filter code is stored here as signed 32-bit.
    # https://www.labviewwiki.org/wiki/Control_class
    1073741833: "Mouse Move",
    1073741836: "Key Up",
    1073741838: "Mouse Leave",
    1073741839: "Mouse Enter",
    1073741876: "Shortcut Menu Selection (User)",
    1073741878: "Shortcut Menu Selection (App)",
    -2147483641: "Mouse Down?",
    -2147483638: "Key Down?",
    -2147483637: "Key Repeat?",
    -2147483597: "Shortcut Menu Activation?",
    # https://www.labviewwiki.org/wiki/VI_class
    1073741849: "Panel Close",
    1073741851: "Menu Selection (App)",
    # https://www.labviewwiki.org/wiki/VI_class (names Panel Resize, 1073741843)
    1073741843: "Panel Resize",
    # https://www.labviewwiki.org/wiki/Application_class
    1073741857: "VI Activation",
    # https://www.labviewwiki.org/wiki/Pane_class
    1073741884: "Pane Size",
    # https://www.labviewwiki.org/wiki/MulticolumnListbox_class
    1073741837: "Double Click",
    # https://www.labviewwiki.org/wiki/WaveformGraph_class (a filter event, stored
    # as signed 32-bit 2147483687; the IntensityGraph_class page lists it too)
    -2147483609: "Cursor Grab?",
    # https://www.labviewwiki.org/wiki/TreeControl_class
    1073741846: "Double Click",
    1073741854: "Item Open",
    1073741855: "Item Close",
    1073741880: "Edit Cell",
    -2147483593: "Edit Cell?",
}


def extract_event_structures(
    root: ET.Element,
    fp_xml_path: Path | str | None = None,
) -> list[ParsedEventStructure]:
    """Extract Event Structures with frame mappings.

    Args:
        root: Block-diagram XML root element.
        fp_xml_path: Path to the VI's ``*_FPHb.xml`` (front-panel heap),
            needed to resolve an ``EventSpec.ddoUID`` to its control's
            caption when reconstructing non-displayed frames' labels. Frame
            labels degrade to the bare ``"[N]"``/event-type-only form when
            omitted (e.g. no front panel available).

    Returns:
        List of ParsedEventStructure, one per ``class="eventStruct"`` element.
    """
    fp_root = _parse_fp_root(fp_xml_path)
    structures: list[ParsedEventStructure] = []
    for elem in root.findall(".//*[@class='eventStruct']"):
        uid = elem.get("uid")
        if not uid:
            continue
        es = _extract_one_event_structure(elem, uid, fp_root)
        if es:
            structures.append(es)
    return structures


def _parse_fp_root(fp_xml_path: Path | str | None) -> ET.Element | None:
    """Parse the front-panel heap, or None if unavailable — the caption
    lookup then degrades gracefully rather than crashing."""
    if fp_xml_path is None:
        return None
    path = Path(fp_xml_path)
    if not path.exists():
        return None
    return parsed_xml(path)


def _extract_one_event_structure(
    elem: ET.Element,
    uid: str,
    fp_root: ET.Element | None,
) -> ParsedEventStructure | None:
    diag_list = elem.find("diagramList")
    diag_elems = (
        diag_list.findall("SL__arrayElement[@class='diag']")
        if diag_list is not None
        else []
    )
    if not diag_elems:
        return None
    num_frames = len(diag_elems)

    tunnels = _extract_event_tunnels(elem)
    event_types_recorded = elem.find("EventNodeEvents") is not None
    event_specs = (
        _extract_event_specs(elem, fp_root)
        if event_types_recorded
        else _extract_unrecorded_event_specs(diag_elems, fp_root)
    )
    labels, displayed = _resolve_frame_labels(elem, num_frames, event_specs)
    data_node_uids = _list_uids(elem.find("dataNodeList"))
    filter_node_uids = _list_uids(elem.find("filterNodeList"))

    frames: list[EventFrame] = []
    for idx, diag_elem in enumerate(diag_elems):
        inner_node_uids = frame_inner_node_uids(diag_elem)
        inner_node_uids += _frame_extra_node_uids(
            inner_node_uids,
            data_node_uids,
            filter_node_uids,
            idx,
        )
        frames.append(
            EventFrame(
                index=idx,
                event_label=labels[idx],
                events=event_specs.get(idx, []),
                inner_node_uids=inner_node_uids,
                bg_color=heap_color(diag_elem.findtext("bgColor")),
            )
        )

    return ParsedEventStructure(
        uid=uid,
        frames=frames,
        tunnels=tunnels,
        displayed_frame=displayed,
        filter_node_uids=frozenset(u for u in filter_node_uids if u),
    )


def _extract_event_tunnels(elem: ET.Element) -> list[Tunnel]:
    """Extract the structure's own boundary tunnels from its ``termList``.

    Same per-frame-array shape as a case structure's ``selTun`` for every
    dco class involved (see ``EVENT_TUNNEL_DCO_CLASSES``); reuses the shared
    generic extractor rather than reimplementing it (unlike disable.py,
    there's no cross-module import cycle here to avoid).
    """
    tunnels: list[Tunnel] = []
    term_list_elem = elem.find("termList")
    if term_list_elem is None:
        return tunnels
    for term_elem in term_list_elem.findall("SL__arrayElement[@class='term']"):
        dco = term_elem.find("dco")
        if dco is None:
            continue
        dco_class = dco.get("class", "")
        if dco_class not in EVENT_TUNNEL_DCO_CLASSES:
            continue
        tunnels.extend(extract_tunnel_mapping(dco, dco_class, per_frame=True))
    return tunnels


def _list_uids(list_elem: ET.Element | None) -> list[str | None]:
    """Per-frame uid list from ``dataNodeList``/``filterNodeList`` — index i
    is frame i's data/filter node uid, or ``None`` when the heap's own
    ``uid="0"`` marks "no node for this frame" (a frame with no event-data
    fields wired, or that doesn't use the Filter Node at all)."""
    if list_elem is None:
        return []
    uids: list[str | None] = []
    for e in list_elem.findall("SL__arrayElement"):
        u = e.get("uid")
        uids.append(u if u and u != "0" else None)
    return uids


def _frame_extra_node_uids(
    existing: list[str],
    data_node_uids: list[str | None],
    filter_node_uids: list[str | None],
    idx: int,
) -> list[str]:
    """The frame's own Event Data Node / Event Filter Node uid(s), if any and
    not already picked up by ``frame_inner_node_uids`` (they never are —
    ``eventDataNode`` isn't a STRUCTURE_NODE_CLASSES member, so the shared
    zPlaneList structure-scan skips it; listed here explicitly instead, keyed
    by the authoritative per-frame ``dataNodeList``/``filterNodeList`` heap
    arrays rather than a generic zPlaneList walk)."""
    extra: list[str] = []
    for uids in (data_node_uids, filter_node_uids):
        if idx < len(uids) and uids[idx] and uids[idx] not in existing:
            extra.append(uids[idx])  # type: ignore[arg-type]
    return extra


def _signed_int(text: str | None) -> int | None:
    """A stored whole number (``regFlags`` is a signed 32-bit number, so a set
    top bit reads negative); None when the tag is absent or not a number."""
    if text is None or not text.strip().lstrip("-").isdigit():
        return None
    return int(text)


def _extract_event_specs(
    elem: ET.Element, fp_root: ET.Element | None
) -> dict[int, list[FrameEvent]]:
    """Per-frame ``EventSpec`` info, keyed by ``diagramIdx`` — the ONLY heap
    source correlating a frame to its source control and event-type code
    (see module docstring). ``EventNodeEvents`` is the eventStruct's own
    array of ``EventSpec`` elements; a frame that handles several events has
    one element for each, kept in file order, each with its part of the frame
    label (``_format_event_source``). Absent (or malformed) entries are
    simply skipped, leaving that frame's reconstruction to degrade to
    ``"[N]"``.
    """
    specs: dict[int, list[FrameEvent]] = {}
    events_list = elem.find("EventNodeEvents")
    if events_list is None:
        return specs
    for spec_elem in events_list.findall("SL__arrayElement[@class='EventSpec']"):
        idx_text = spec_elem.findtext("diagramIdx")
        if idx_text is None or not idx_text.lstrip("-").isdigit():
            continue
        ddo_uid = spec_elem.findtext("ddoUID")
        type_text = spec_elem.findtext("type")
        dyn_text = spec_elem.findtext("dynIndex")
        dyn_index = int(dyn_text) if dyn_text and dyn_text.isdigit() else 0
        reg_flags = _signed_int(spec_elem.findtext("regFlags"))
        event = FrameEvent(
            source_code=_signed_int(spec_elem.findtext("source")),
            lock_panel=(
                None if reg_flags is None else bool(reg_flags & REG_FLAG_LOCK_PANEL)
            ),
            reg_flags_other=(
                0
                if reg_flags is None
                else (reg_flags & REG_FLAGS_MASK) & ~REG_FLAG_LOCK_PANEL
            ),
            dyn_index=dyn_index or None,
            source_ddo_uid=ddo_uid if ddo_uid and ddo_uid != "0" else None,
            type_code=(
                int(type_text)
                if type_text and type_text.lstrip("-").isdigit()
                else None
            ),
        )
        event.label = _format_event_source(event, fp_root)
        specs.setdefault(int(idx_text), []).append(event)
    return specs


def _extract_unrecorded_event_specs(
    diag_elems: list[ET.Element], fp_root: ET.Element | None
) -> dict[int, list[FrameEvent]]:
    """The events of a structure saved before LabVIEW 10, which stores no
    ``EventNodeEvents``: each frame's own registration node (``sRN``) holds a
    front-panel terminal (``fPTerm``) for every control the frame handles an event
    of, and that control's ``fPDCO`` holds the control's ``ddo``. The event type is
    stored nowhere, so each event has ``type_code`` None; a frame with no
    ``fPTerm`` has one event with no source and no type."""
    specs: dict[int, list[FrameEvent]] = {}
    for idx, diag in enumerate(diag_elems):
        for node in diag.findall(
            f"nodeList/SL__arrayElement[@class='{NODE_CLASS_SHIFT_REG}']"
        ):
            for term in node.findall(
                f"termList/SL__arrayElement[@class='{FP_TERMINAL_CLASS}']"
            ):
                if fp_root is None:
                    break
                dco = term.find("dco")
                uid = dco.get("uid") if dco is not None else None
                fpdco = (
                    fp_root.find(f".//*[@class='fPDCO'][@uid='{uid}']") if uid else None
                )
                ddo = fpdco_ddo(fpdco) if fpdco is not None else None
                ddo_uid = ddo.get("uid") if ddo is not None else None
                if not ddo_uid:
                    continue
                event = FrameEvent(
                    source_code=EventSourceKind.FRONT_PANEL,
                    source_ddo_uid=ddo_uid,
                )
                event.label = _format_event_source(event, fp_root)
                specs.setdefault(idx, []).append(event)
        if idx not in specs:
            specs[idx] = [FrameEvent(label=EVENT_NOT_RECORDED)]
    return specs


def _resolve_control_caption(
    fp_root: ET.Element | None,
    ddo_uid: str,
) -> str | None:
    """The source control's caption, read from the FRONT-PANEL heap's own
    control element (keyed by ``EventSpec.ddoUID``) — the same
    ``extract_label``-on-a-control lookup ``vi.py``'s ``_parse_ddo`` already
    uses for front-panel control names. A control that is a type definition
    instance is recorded as a ``typeDef`` wrapper around the type definition's own
    control, and the event names that inner control; the instance's label is the
    wrapper's (``typedef_instance_of``). None if the FP heap is unavailable, the
    uid isn't found, or the control carries no label text (clean-room: degrade
    rather than guess)."""
    if fp_root is None:
        return None
    control = fp_root.find(f".//*[@uid='{ddo_uid}'][@class]")
    if control is None:
        return None
    typedef = typedef_instance_of(fp_root, control)
    return extract_label(control if typedef is None else typedef)


def event_type_name(code: int | None) -> str | None:
    """The name of event type ``code``: its ``CONFIRMED_EVENT_TYPES`` name,
    ``User Event`` for ``USER_EVENT_TYPE_CODE``, else ``None``."""
    if code is None:
        return None
    if code == USER_EVENT_TYPE_CODE:
        return _USER_EVENT_TYPE_NAME
    return CONFIRMED_EVENT_TYPES.get(code)


def frame_label(idx: int, parts: list[str]) -> str:
    """Frame ``idx``'s display label: ``[N]`` then each event's part, in saved
    order, joined by ``, `` as a case frame joins its values; an empty part is
    left out. For a frame of one event this is LabVIEW's own displayed-frame
    format (``[N] "<Control>": <EventType>``) exactly."""
    sources = ", ".join(part for part in parts if part)
    return f"[{idx}] {sources}" if sources else f"[{idx}]"


def _format_event_source(spec: FrameEvent, fp_root: ET.Element | None) -> str:
    """One event's part of a frame label: ``"<Control>": <EventType>``.
    Degrades honestly — a control that can't be resolved is omitted, and a
    ``type`` code not in the clean-room-verified ``CONFIRMED_EVENT_TYPES``
    table becomes an explicit ``<unknown event 0x...>`` sentinel: never a
    guessed event NAME, but never a silently blank part either, so the label
    states plainly that we don't recognise the event type (and carries the raw
    code for lookup/reporting). Empty when the event has neither."""
    caption = (
        _resolve_control_caption(fp_root, spec.source_ddo_uid)
        if spec.source_ddo_uid
        else None
    )
    type_name = (
        CONFIRMED_EVENT_TYPES.get(spec.type_code)
        if spec.type_code is not None
        else None
    )
    # A real type code we haven't clean-room-confirmed: show a sentinel with the
    # raw code, not a fabricated name and not nothing.
    if type_name is None and spec.type_code is not None:
        type_name = f"<unknown event 0x{spec.type_code & 0xFFFFFFFF:08X}>"
    if caption and type_name:
        return f'"{caption}": {type_name}'
    if caption:
        return f'"{caption}": {EVENT_TYPE_NOT_RECORDED}'
    return type_name or ""


def _resolve_frame_labels(
    elem: ET.Element,
    num_frames: int,
    event_specs: dict[int, list[FrameEvent]],
) -> tuple[list[str], int | None]:
    """Per-frame display labels: every frame is RECONSTRUCTED from its
    ``EventSpec`` entries (see ``frame_label``); the frame LabVIEW last
    displayed (heap ``dIdx``, omitted when 0 — the same "XML omits a 0
    field" convention as ``parmIndex``/``paramIdx`` elsewhere in this parser)
    then gets its own precomputed ``selString`` text INSTEAD, verbatim —
    LabVIEW's own rendering already includes the bracketed index, e.g.
    ``[3] "copyrights": Value Change`` or ``[0] Timeout`` — that faithful
    text is the ground truth this reconstruction was verified against, and
    it always wins over the reconstruction for its own frame.
    """
    labels = [
        frame_label(i, [event.label for event in event_specs.get(i, [])])
        for i in range(num_frames)
    ]
    # Event frames use the "omit dIdx when 0" convention, so absent -> frame 0.
    displayed = parse_displayed_frame(elem, num_frames, absent_is_zero=True)
    if displayed is None:
        return labels, None
    sel = elem.find("selString")
    if sel is not None:
        text_elem = sel.find("textRec/text")
        if text_elem is not None and text_elem.text:
            label = clean_labview_string(text_elem.text).strip()
            if label:
                labels[displayed] = label
    return labels, displayed
