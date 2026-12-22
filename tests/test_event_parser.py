"""Tests for event structure parsing — frame labels and border tunnels.

Mirrors test_case_parser.py's style (minimal synthetic XML), covering the
three things this parser slice is responsible for: (1) per-frame display
labels — faithful for the ONE frame LabVIEW last displayed, RECONSTRUCTED
from that frame's ``EventSpec`` for every other frame (source control
caption via the front-panel heap + a clean-room-confirmed event-type name),
degrading to an honest ``"[N]"`` when unresolvable; (2) the four dco classes
that carry data across the structure boundary, all sharing the same
per-frame-array tunnel shape; and (3) an end-to-end check against the real
VI Tester About.vi heap XML (task #75 follow-up).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from lvkit.cache_paths import LibraryRoots
from lvkit.extractor import resolve_extracted
from lvkit.parser.nodes.event import (
    CONFIRMED_EVENT_TYPES,
    USER_EVENT_TYPE_CODE,
    event_type_name,
    extract_event_structures,
)
from tests.samples import SAMPLES_ROOT

_SAMPLES_ROOT = SAMPLES_ROOT
# An EventSpec.type code with no entry in the confirmed table.
_UNCONFIRMED_CODE = 0x400000FF
_VI_TESTER_ABOUT_DIR = (
    _SAMPLES_ROOT
    / "JKI-VI-Tester/source/User Interfaces/Graphical Test Runner"
    / "Graphical Test Runner Support"
)


def _build_event_xml(
    struct_uid: str,
    *,
    num_frames: int = 2,
    d_idx: int | None = None,
    sel_string: str | None = None,
    tunnel_specs: list[tuple[str, str, list[str]]] | None = None,
    data_node_uids: list[str] | None = None,
    filter_node_uids: list[str] | None = None,
    event_specs: list[tuple[int, str, int]] | None = None,
) -> ET.Element:
    """Build minimal XML for an event structure.

    Args:
        struct_uid: UID for the eventStruct element.
        num_frames: number of diagram frames to create.
        d_idx: heap ``dIdx`` (displayed-frame index), omitted if None.
        sel_string: raw ``selString/textRec/text`` content (heap wraps the
            whole thing in literal quote characters, e.g. ``'" [1] Timeout "'``).
        tunnel_specs: list of (outer_uid, dco_class, [inner_uid, ...]) — the
            eventStruct's own boundary terminals.
        data_node_uids: per-frame ``dataNodeList`` uids ("0" = none).
        filter_node_uids: per-frame ``filterNodeList`` uids ("0" = none).
        event_specs: list of (diagramIdx, ddoUID, type) — the heap's
            ``EventNodeEvents/EventSpec`` entries used to reconstruct a
            frame's label (``ddoUID="0"`` means no source control).
    """
    root = ET.Element("root")
    es = ET.SubElement(
        root,
        "SL__arrayElement",
        attrib={
            "class": "eventStruct",
            "uid": struct_uid,
        },
    )

    # A structure of LabVIEW 10 or later stores its events, even when it has none.
    events_list = ET.SubElement(es, "EventNodeEvents")
    for diagram_idx, ddo_uid, type_code in event_specs or []:
        spec = ET.SubElement(
            events_list,
            "SL__arrayElement",
            attrib={
                "class": "EventSpec",
            },
        )
        ET.SubElement(spec, "diagramIdx").text = str(diagram_idx)
        ET.SubElement(spec, "ddoUID").text = ddo_uid
        ET.SubElement(spec, "type").text = str(type_code)

    term_list = ET.SubElement(es, "termList")
    for outer_uid, dco_class, inner_uids in tunnel_specs or []:
        term = ET.SubElement(
            term_list,
            "SL__arrayElement",
            attrib={
                "class": "term",
                "uid": outer_uid,
            },
        )
        dco = ET.SubElement(term, "dco", attrib={"class": dco_class})
        dco_tl = ET.SubElement(dco, "termList")
        for iu in inner_uids:
            ET.SubElement(dco_tl, "SL__arrayElement", attrib={"uid": iu})
        # Outer face is the LAST element in the dco's own termList.
        ET.SubElement(dco_tl, "SL__arrayElement", attrib={"uid": outer_uid})

    diag_list = ET.SubElement(es, "diagramList")
    for i in range(num_frames):
        ET.SubElement(
            diag_list,
            "SL__arrayElement",
            attrib={
                "class": "diag",
                "uid": f"diag_{i}",
            },
        )

    if d_idx is not None:
        ET.SubElement(es, "dIdx").text = str(d_idx)

    if sel_string is not None:
        sel = ET.SubElement(es, "selString")
        text_rec = ET.SubElement(sel, "textRec")
        ET.SubElement(text_rec, "text").text = sel_string

    if data_node_uids is not None:
        dnl = ET.SubElement(es, "dataNodeList")
        for u in data_node_uids:
            ET.SubElement(dnl, "SL__arrayElement", attrib={"uid": u})

    if filter_node_uids is not None:
        fnl = ET.SubElement(es, "filterNodeList")
        for u in filter_node_uids:
            ET.SubElement(fnl, "SL__arrayElement", attrib={"uid": u})

    return root


class TestFrameLabels:
    def test_frames_default_to_bracket_index_placeholder(self):
        """No dIdx/selString at all -- every frame gets an honest [N]."""
        root = _build_event_xml("es1", num_frames=3)
        es = extract_event_structures(root)[0]
        assert [f.event_label for f in es.frames] == ["[0]", "[1]", "[2]"]
        assert es.displayed_frame == 0

    def test_displayed_frame_gets_faithful_selstring_label(self):
        """LabVIEW's own bracketed rendering (heap wraps it in quote chars)
        is used verbatim for the displayed frame; every other frame keeps
        its placeholder."""
        root = _build_event_xml(
            "es1",
            num_frames=3,
            d_idx=1,
            sel_string='" [1] Timeout "',
        )
        es = extract_event_structures(root)[0]
        assert es.displayed_frame == 1
        assert es.frames[0].event_label == "[0]"
        assert es.frames[1].event_label == "[1] Timeout"
        assert es.frames[2].event_label == "[2]"

    def test_quoted_control_name_label_preserved(self):
        """A control-sourced event's label keeps its quoted control name
        AND the bracketed index, e.g. LabVIEW's own
        ``[3] "copyrights": Value Change`` (VI Tester About.vi, task #75)."""
        root = _build_event_xml(
            "es1",
            num_frames=4,
            d_idx=3,
            sel_string='" [3] "copyrights": Value Change "',
        )
        es = extract_event_structures(root)[0]
        assert es.frames[3].event_label == '[3] "copyrights": Value Change'

    def test_unconfirmed_event_type_shows_unknown_sentinel(self):
        """An event type code not in the clean-room-verified table becomes an
        explicit ``<unknown event 0x...>`` sentinel carrying the raw code --
        never a guessed name, never a silently blank frame."""
        root = _build_event_xml(
            "es1",
            num_frames=3,
            event_specs=[(2, "0", _UNCONFIRMED_CODE)],
        )
        es = extract_event_structures(root)[0]
        assert es.frames[2].event_label == "[2] <unknown event 0x400000FF>"
        # A confirmed code still resolves to its name, not the sentinel; a
        # frame with no spec at all stays a bare [N].
        assert es.frames[0].event_label == "[0]"

    def test_missing_didx_defaults_to_frame_0(self):
        """Heap omits dIdx when it's 0 (same convention as parmIndex/
        paramIdx elsewhere in this parser)."""
        root = _build_event_xml(
            "es1",
            num_frames=2,
            sel_string='" [0] Timeout "',
        )
        es = extract_event_structures(root)[0]
        assert es.displayed_frame == 0
        assert es.frames[0].event_label == "[0] Timeout"
        assert es.frames[1].event_label == "[1]"

    def test_out_of_range_didx_ignored(self):
        """A dIdx pointing past the frame count never crashes and never
        mislabels — displayed_frame is None, every frame keeps its
        placeholder."""
        root = _build_event_xml(
            "es1",
            num_frames=2,
            d_idx=5,
            sel_string='" [5] Bogus "',
        )
        es = extract_event_structures(root)[0]
        assert es.displayed_frame is None
        assert [f.event_label for f in es.frames] == ["[0]", "[1]"]


def _build_fp_xml(tmp_path, ddo_captions: dict[str, str]) -> Path:
    """A minimal front-panel heap with one ``ddo`` per uid, each carrying a
    ``partsList/label`` caption — same shape ``extract_label`` reads off a
    real control's ddo (see ``_resolve_control_caption``)."""
    fp_root = ET.Element("root")
    for uid, caption in ddo_captions.items():
        fpdco = ET.SubElement(
            fp_root,
            "SL__arrayElement",
            attrib={
                "class": "fPDCO",
                "uid": f"dco_{uid}",
            },
        )
        ddo = ET.SubElement(fpdco, "ddo", attrib={"class": "stdBool", "uid": uid})
        parts_list = ET.SubElement(ddo, "partsList")
        label = ET.SubElement(
            parts_list,
            "SL__arrayElement",
            attrib={
                "class": "label",
            },
        )
        text_rec = ET.SubElement(label, "textRec")
        ET.SubElement(text_rec, "text").text = f'"{caption}"'
    fp_path = tmp_path / "fp.xml"
    ET.ElementTree(fp_root).write(fp_path)
    return fp_path


class TestEventSpecReconstruction:
    """Non-displayed frames' labels, reconstructed from ``EventSpec``
    (``ddoUID`` -> front-panel control caption, ``type`` -> confirmed
    event-type name) — see event.py module docstring, verified against VI
    Tester About.vi (task #75 follow-up)."""

    def test_two_sources_on_the_same_non_displayed_frame(self, tmp_path):
        fp_path = _build_fp_xml(tmp_path, {"55": "Start", "56": "Stop"})
        root = _build_event_xml(
            "es1",
            d_idx=0,
            sel_string='"[0] Timeout"',
            event_specs=[
                (1, "55", 1073741826),
                (0, "0", 1073741825),
                (1, "56", 1073741826),
            ],
        )
        es = extract_event_structures(root, fp_path)[0]
        assert es.frames[0].event_label == "[0] Timeout"
        assert es.frames[1].event_label == (
            '[1] "Start": Value Change, "Stop": Value Change'
        )

    def test_no_fp_heap_omits_unresolvable_control(self):
        """No FP heap path given at all: the control can't be resolved, but
        a confirmed event type still isn't withheld — same "omit what can't
        be known" degrade as an unresolvable ddoUID (test below)."""
        root = _build_event_xml(
            "es1",
            num_frames=1,
            event_specs=[(0, "55", 1073741826)],
        )
        es = extract_event_structures(root)[0]
        assert es.frames[0].event_label == "[0] Value Change"

    def test_control_and_confirmed_type_with_fp_heap(self, tmp_path):
        fp_path = _build_fp_xml(tmp_path, {"55": "Cancel"})
        root = _build_event_xml(
            "es1",
            num_frames=1,
            event_specs=[(0, "55", 1073741826)],
        )
        es = extract_event_structures(root, fp_path)[0]
        assert es.frames[0].event_label == '[0] "Cancel": Value Change'

    def test_no_source_control_ddouid_zero(self, tmp_path):
        """ddoUID=0 means no source control (pane/app/filter event) — the
        control name is omitted, never fabricated."""
        fp_path = _build_fp_xml(tmp_path, {})
        root = _build_event_xml(
            "es1",
            num_frames=1,
            event_specs=[(0, "0", 1073741825)],
        )
        es = extract_event_structures(root, fp_path)[0]
        assert es.frames[0].event_label == "[0] Timeout"

    def test_unconfirmed_type_code_shows_sentinel_with_caption(self, tmp_path):
        """A type code not yet clean-room confirmed is never guessed at, but is
        shown as an explicit <unknown event 0x...> sentinel alongside the
        resolved control caption."""
        fp_path = _build_fp_xml(tmp_path, {"55": "Cancel"})
        root = _build_event_xml(
            "es1",
            num_frames=1,
            event_specs=[(0, "55", _UNCONFIRMED_CODE)],
        )
        es = extract_event_structures(root, fp_path)[0]
        assert es.frames[0].event_label == ('[0] "Cancel": <unknown event 0x400000FF>')

    def test_no_control_and_unconfirmed_type_shows_sentinel(self, tmp_path):
        """No control and an unconfirmed type: the frame still names the
        unknown event (with its raw code), never a bare [N] and never a
        fabricated name."""
        fp_path = _build_fp_xml(tmp_path, {})
        root = _build_event_xml(
            "es1",
            num_frames=1,
            event_specs=[(0, "0", _UNCONFIRMED_CODE)],
        )
        es = extract_event_structures(root, fp_path)[0]
        assert es.frames[0].event_label == "[0] <unknown event 0x400000FF>"

    def test_unresolvable_ddo_uid_omits_control(self, tmp_path):
        """A ddoUID with no matching ddo in the FP heap degrades to omitting
        the control, rather than crashing or fabricating a name."""
        fp_path = _build_fp_xml(tmp_path, {"55": "Cancel"})
        root = _build_event_xml(
            "es1",
            num_frames=1,
            event_specs=[(0, "9999", 1073741826)],
        )
        es = extract_event_structures(root, fp_path)[0]
        assert es.frames[0].event_label == "[0] Value Change"

    def test_displayed_frame_faithful_text_wins_over_reconstruction(
        self,
        tmp_path,
    ):
        """The displayed frame's own heap selString always wins, even if its
        EventSpec would reconstruct to the same thing (cross-check, not a
        source of truth)."""
        fp_path = _build_fp_xml(tmp_path, {"775": "copyrights"})
        root = _build_event_xml(
            "es1",
            num_frames=1,
            d_idx=0,
            sel_string='" [0] "copyrights": Value Change "',
            event_specs=[(0, "775", 1073741826)],
        )
        es = extract_event_structures(root, fp_path)[0]
        assert es.frames[0].event_label == '[0] "copyrights": Value Change'

    def test_frame_with_no_event_spec_falls_back_to_placeholder(self):
        """A frame index missing from EventNodeEvents (malformed heap) keeps
        the honest [N] placeholder instead of crashing."""
        root = _build_event_xml(
            "es1",
            num_frames=2,
            event_specs=[(0, "55", 1073741826)],
        )
        es = extract_event_structures(root)[0]
        assert es.frames[1].event_label == "[1]"


def _label_part(text: str) -> str:
    return (
        f'<SL__arrayElement class="label"><textRec><text>"{text}"</text></textRec>'
        "</SL__arrayElement>"
    )


def _typedef_fp_xml(tmp_path) -> Path:
    """A front-panel heap with type definition instances (a ``typeDef`` element whose
    ``partsList`` holds its label and the type definition's own control): ``Refresh``
    around an unlabelled Boolean (uid 3432), ``Font`` around a Combo Box the type
    definition labels ``Small Fonts`` (3500), and ``Body`` around a cluster (3600)
    with a labelled field ``Line`` (3601); beside a plain Boolean ``Cancel`` (55)."""
    path = tmp_path / "typedef_fp.xml"
    path.write_text(
        "<root>"
        '<SL__arrayElement class="fPDCO" uid="900"><ddo class="typeDef" uid="3400">'
        f"<partsList>{_label_part('Refresh')}"
        '<SL__arrayElement class="stdBool" uid="3432">'
        "<typeDesc>TypeID(1)</typeDesc></SL__arrayElement></partsList></ddo>"
        "</SL__arrayElement>"
        '<SL__arrayElement class="fPDCO" uid="902"><ddo class="typeDef" uid="3410">'
        f"<partsList>{_label_part('Font')}"
        '<SL__arrayElement class="stdComboBox" uid="3500">'
        "<typeDesc>TypeID(1)</typeDesc><partsList>"
        f"{_label_part('Small Fonts')}</partsList></SL__arrayElement>"
        "</partsList></ddo></SL__arrayElement>"
        '<SL__arrayElement class="fPDCO" uid="903"><ddo class="typeDef" uid="3420">'
        f"<partsList>{_label_part('Body')}"
        '<SL__arrayElement class="stdClust" uid="3600">'
        "<typeDesc>TypeID(1)</typeDesc><paneHierarchy><zPlaneList>"
        '<SL__arrayElement class="stdString" uid="3601"><partsList>'
        f"{_label_part('Line')}</partsList></SL__arrayElement>"
        "</zPlaneList></paneHierarchy></SL__arrayElement>"
        "</partsList></ddo></SL__arrayElement>"
        '<SL__arrayElement class="fPDCO" uid="901"><ddo class="stdBool" uid="55">'
        f"<partsList>{_label_part('Cancel')}</partsList></ddo></SL__arrayElement>"
        "</root>",
        encoding="utf-8",
    )
    return path


class TestTypedefInstanceSource:
    """An event whose source is a type definition instance names the control by the
    instance's label (the ``typeDef`` wrapper's), not the type definition's inner
    control's (``_resolve_control_caption``); a control that is not the wrapped
    control keeps its own label."""

    def test_typedef_instance_source_takes_the_wrapper_label(self, tmp_path):
        fp_path = _typedef_fp_xml(tmp_path)
        root = _build_event_xml(
            "es1",
            num_frames=5,
            event_specs=[
                (0, "3432", 1073741826),
                (1, "3500", 1073741826),
                (2, "3600", 1073741826),
                (3, "3601", 1073741826),
                (4, "55", 1073741826),
            ],
        )
        es = extract_event_structures(root, fp_path)[0]
        assert [f.event_label for f in es.frames] == [
            '[0] "Refresh": Value Change',
            '[1] "Font": Value Change',
            '[2] "Body": Value Change',
            '[3] "Line": Value Change',
            '[4] "Cancel": Value Change',
        ]

    def test_unknown_uid_still_omits_the_control(self, tmp_path):
        fp_path = _typedef_fp_xml(tmp_path)
        root = _build_event_xml(
            "es1", num_frames=1, event_specs=[(0, "9999", 1073741826)]
        )
        es = extract_event_structures(root, fp_path)[0]
        assert es.frames[0].event_label == "[0] Value Change"


class TestBorderTunnels:
    def test_all_four_event_tunnel_dco_classes_extracted(self):
        """selTun, both eventDynDCO instances (registration in/out), and
        eventTimeOut all share the same per-frame-array shape -- N inner
        tunnels per outer, for N frames."""
        root = _build_event_xml(
            "es1",
            num_frames=3,
            tunnel_specs=[
                ("dyn_in", "eventDynDCO", ["dyn_in_f0", "dyn_in_f1", "dyn_in_f2"]),
                ("dyn_out", "eventDynDCO", ["dyn_out_f0", "dyn_out_f1", "dyn_out_f2"]),
                ("timeout", "eventTimeOut", ["to_f0", "to_f1", "to_f2"]),
                ("stop", "selTun", ["stop_f0", "stop_f1", "stop_f2"]),
            ],
        )
        es = extract_event_structures(root)[0]
        assert len(es.tunnels) == 12
        by_type: dict[str, list[str]] = {}
        for t in es.tunnels:
            by_type.setdefault(t.tunnel_type, []).append(t.inner_terminal_uid)
        assert by_type["eventDynDCO"] == [
            "dyn_in_f0",
            "dyn_in_f1",
            "dyn_in_f2",
            "dyn_out_f0",
            "dyn_out_f1",
            "dyn_out_f2",
        ]
        assert by_type["eventTimeOut"] == ["to_f0", "to_f1", "to_f2"]
        assert by_type["selTun"] == ["stop_f0", "stop_f1", "stop_f2"]
        assert all(
            t.outer_terminal_uid == "timeout"
            for t in es.tunnels
            if t.tunnel_type == "eventTimeOut"
        )

    def test_non_event_tunnel_dco_class_ignored(self):
        """A dco class this structure doesn't recognize as a boundary tunnel
        (e.g. a plain constant DCO) produces no tunnel."""
        root = _build_event_xml(
            "es1",
            num_frames=2,
            tunnel_specs=[("x", "bDConstDCO", ["x_f0", "x_f1"])],
        )
        es = extract_event_structures(root)[0]
        assert es.tunnels == []

    def test_no_tunnels_when_termlist_empty(self):
        root = _build_event_xml("es1", num_frames=2)
        es = extract_event_structures(root)[0]
        assert es.tunnels == []


class TestDataAndFilterNodeUids:
    def test_data_node_uid_folded_into_frame_inner_node_uids(self):
        root = _build_event_xml(
            "es1",
            num_frames=2,
            data_node_uids=["dn0", "dn1"],
        )
        es = extract_event_structures(root)[0]
        assert "dn0" in es.frames[0].inner_node_uids
        assert "dn1" in es.frames[1].inner_node_uids

    def test_zero_uid_means_no_node_for_that_frame(self):
        """Heap uid="0" marks "no data/filter node for this frame" -- must
        not be folded in as a real node reference."""
        root = _build_event_xml(
            "es1",
            num_frames=2,
            data_node_uids=["0", "dn1"],
            filter_node_uids=["fn0", "0"],
        )
        es = extract_event_structures(root)[0]
        assert es.frames[0].inner_node_uids == ["fn0"]
        assert es.frames[1].inner_node_uids == ["dn1"]

    def test_both_data_and_filter_node_on_same_frame(self):
        root = _build_event_xml(
            "es1",
            num_frames=1,
            data_node_uids=["dn0"],
            filter_node_uids=["fn0"],
        )
        es = extract_event_structures(root)[0]
        assert set(es.frames[0].inner_node_uids) == {"dn0", "fn0"}


class TestNoEventStructures:
    def test_no_eventstruct_elements_returns_empty(self):
        root = ET.Element("root")
        assert extract_event_structures(root) == []

    def test_eventstruct_without_diagrams_skipped(self):
        """An eventStruct with no diagramList/diag children is malformed --
        skip it rather than emit a frameless structure."""
        root = ET.Element("root")
        ET.SubElement(
            root,
            "SL__arrayElement",
            attrib={
                "class": "eventStruct",
                "uid": "es1",
            },
        )
        assert extract_event_structures(root) == []


def _has_vi_tester_about() -> bool:
    return (_VI_TESTER_ABOUT_DIR / "VI Tester About.vi").exists()


@pytest.mark.skipif(
    not _has_vi_tester_about(),
    reason="JKI-VI-Tester sample not present",
)
class TestViTesterAboutFixture:
    """End-to-end reconstruction against the real VI Tester About.vi heap
    XML (task #75 follow-up) -- proven ground truth:

    - frame 0: ddoUID 55 -> "Cancel", type 1073741826 (Value Change)
    - frame 1: ddoUID 1124 -> "Website Button", type 1073741826
    - frame 2: ddoUID 0 (no control), type -2147483645 (Panel Close?)
    - frame 3: ddoUID 775 -> "copyrights", type 1073741826 -- matches the
      DISPLAYED frame's own faithful heap text exactly (cross-check)
    """

    @pytest.mark.needs_samples
    def test_reconstructed_labels_match_ground_truth(self):
        vi_path = _VI_TESTER_ABOUT_DIR / "VI Tester About.vi"
        bd_xml, fp_xml, _ = resolve_extracted(vi_path, roots=LibraryRoots())
        bd_root = ET.parse(bd_xml).getroot()

        structures = extract_event_structures(bd_root, fp_xml)
        assert len(structures) == 1
        es = structures[0]
        labels = [f.event_label for f in es.frames]

        assert labels[0] == '[0] "Cancel": Value Change'
        assert labels[1] == '[1] "Website Button": Value Change'
        # ddoUID 0 (no control) + the VI-level filter event Panel Close?,
        # confirmed on other corpus VIs' displayed frames (see
        # test_confirmed_type_matches_displayed_frame).
        assert labels[2] == "[2] Panel Close?"
        assert labels[3] == '[3] "copyrights": Value Change'
        assert es.displayed_frame == 3


# Each confirmed event-type code beyond Value Change/Timeout, with the
# sample-corpus VI whose DISPLAYED frame carries it: that frame's own heap
# text names the event, which is the confirmation CONFIRMED_EVENT_TYPES
# requires.
_CONFIRMING_VIS = [
    (
        "JKI-VI-Tester/source/User Interfaces/Graphical Test Runner/"
        "Graphical Test Runner - Main UI - .vi",
        0x40000005,
    ),
    ("ni-labview-icon-editor/resource/plugins/lv_icon.vi", 0x40000008),
    (
        "ni-labview-icon-editor/resource/plugins/NIIconEditor/Miscellaneous/"
        "Buffer for lossless tracking.vi",
        0x40000012,
    ),
    (
        "ni-labview-icon-editor/resource/plugins/NIIconEditor/Miscellaneous/"
        "Icon Editor/Keep IE in Memory.vi",
        0x4000001A,
    ),
    ("configurable-af-example/source/Test Launcher AF Configurable.vi", 0x80000003),
]


def _event_name_of(label: str) -> str:
    """The event-type part of a frame label: ``[3] "Pane": Mouse Up`` ->
    ``Mouse Up``, ``[2] Panel Close?`` -> ``Panel Close?``."""
    text = label.split("] ", 1)[1] if "] " in label else label
    return text.rsplit(": ", 1)[1] if ": " in text else text


@pytest.mark.needs_samples
@pytest.mark.parametrize(("rel_path", "code"), _CONFIRMING_VIS)
def test_confirmed_type_matches_displayed_frame(rel_path: str, code: int) -> None:
    vi_path = _SAMPLES_ROOT / rel_path
    if not vi_path.exists():
        pytest.skip(f"{rel_path} not present in sample corpus")
    bd_xml, _, _ = resolve_extracted(vi_path, roots=LibraryRoots())
    signed = code - (1 << 32) if code & 0x80000000 else code

    checked = 0
    for es in ET.parse(bd_xml).getroot().iter():
        if es.get("class") != "eventStruct":
            continue
        displayed = int(es.findtext("dIdx") or 0)
        specs = [
            int(spec.findtext("type") or 0)
            for spec in es.findall(
                "EventNodeEvents/SL__arrayElement[@class='EventSpec']"
            )
            if int(spec.findtext("diagramIdx") or -1) == displayed
        ]
        if signed not in specs:
            continue
        label = (es.findtext("selString/textRec/text") or "").strip().strip('"').strip()
        assert set(specs) == {signed}, (rel_path, label, specs)
        assert CONFIRMED_EVENT_TYPES[signed] == _event_name_of(label), label
        checked += 1
    assert checked, f"{rel_path}: no displayed frame with code 0x{code:08X}"


@pytest.mark.parametrize(
    ("code", "name"),
    [
        (0x40000013, "Panel Resize"),
        (0x40000021, "VI Activation"),
        (0x4000000D, "Double Click"),
        (0x4000003C, "Pane Size"),
        (0x80000027 - (1 << 32), "Cursor Grab?"),
    ],
)
def test_event_codes_the_labview_wiki_names(code: int, name: str) -> None:
    assert event_type_name(code) == name


def test_event_type_name_names_confirmed_codes_and_the_user_event() -> None:
    assert event_type_name(1073741826) == "Value Change"
    assert event_type_name(USER_EVENT_TYPE_CODE) == "User Event"
    assert event_type_name(None) is None
    assert event_type_name(0x12345) is None
    assert 0x12345 not in CONFIRMED_EVENT_TYPES
