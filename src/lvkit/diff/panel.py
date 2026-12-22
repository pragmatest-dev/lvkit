"""Diff two versions of a front panel: what changed on the panel itself.

What LabVIEW represents: a front panel owns objects (controls and indicators with
their cluster fields, free labels, decorations, groups, tab controls with their
pages, Subpanels), each saved with a uid; a tab page has none (the file keeps only
its caption and colours), so pages are matched by position inside their tab
control. A control is also a block-diagram terminal when it has one; the VI diff
correlates those once (``graph.diff._terminal_changes``) and hands the pairs in, so
a control is never correlated twice.

This module compares the panels and returns plain :class:`PanelChange` values; the
VI diff turns them into its ``ElementChange`` rows (``graph.diff``), merging a
control's panel facts into its terminal's change. A panel's cosmetic changes
(moved, resized, recoloured) are changes: a position is compared in the space of
the object's holder (a pane, a group or a tab page), so moving a group is one
change, not one per object in it. A change whose every fact is one of those is
marked ``cosmetic``, which the viewer's "Hide cosmetic" toggle hides.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from ..graph.diff_frames import FramePairs, FrameStep, Location
from ..graph.lvnet_scalar import lvnet_literal_token
from ..parser.layout import Rect
from ..parser.models import (
    ParsedFPControl,
    ParsedFPDecoration,
    ParsedFPGrouper,
    ParsedFPLabel,
    ParsedFPObject,
    ParsedFPSubPanel,
    ParsedFrontPanel,
)
from ..render.front_panel.controls import control_value_bounds, resolve_glyph
from ..render.front_panel.controls.base import stored_rect
from ..render.front_panel.controls.decoration import decoration_shape
from ..render.front_panel.controls.tab import PagePath
from ..render.front_panel.geometry import Placement, place_panel
from ..render.style import Theme
from .correlate import correlate_by_keys
from .panel_colours import colour_facts, object_colours
from .panel_fields import field_changes
from .panel_pages import PageChange, page_changes, page_location, page_names
from .text import default_fact, identity_details, transition, type_text


class PanelKind(StrEnum):
    """The kinds of panel change: the strings of ``ElementChange.kind`` (a
    control the VI diff finds as a block-diagram terminal keeps the kind
    ``terminal``)."""

    CONTROL = "control"
    INDICATOR = "indicator"
    FIELD = "field"
    FREE_LABEL = "free_label"
    DECORATION = "decoration"
    GROUP = "group"
    TAB_PAGE = "tab_page"
    SUBPANEL = "subpanel"

    @property
    def word(self) -> str:
        """LabVIEW's word for the object, as a change's ``element``."""
        return _WORDS.get(self, self.value)


_WORDS = {
    PanelKind.FIELD: "cluster field",
    PanelKind.FREE_LABEL: "free label",
    PanelKind.TAB_PAGE: "tab page",
}

PANEL_KINDS = frozenset(PanelKind)


@dataclass(frozen=True)
class PanelChange:
    """One change on a front panel. ``uid`` is unique among a diff's changes
    (``fp:`` and the panel uids); ``fp_uid`` is the object's own uid on the side
    the change points at. ``bounds`` / ``bounds_before`` are the object's rect in
    the pane's content frame (the panel picture's), after and before; a cluster
    field's are its own box, or the whole control's when the cluster is an array
    element (or a refnum's data) or the heap has no geometry for it, and its tab
    pages are its control's. ``location_after`` / ``location_before`` are the tab
    pages the object is inside, outermost first."""

    kind: PanelKind
    change: str  # added | removed | modified
    uid: str
    fp_uid: str
    label: str
    element: str
    detail: str | None = None
    bounds: Rect | None = None
    bounds_before: Rect | None = None
    location_after: Location | None = None
    location_before: Location | None = None
    # Every fact of a modified change is a move, a resize or a recolour.
    cosmetic: bool = False


@dataclass
class PanelDiff:
    """Every change of a panel pair. A control's change is held by the pair of
    its uids (before, after) until the VI diff claims it for its terminal's
    change; what is left is a panel-only change."""

    controls: dict[tuple[str | None, str | None], PanelChange] = field(
        default_factory=dict
    )
    others: list[PanelChange] = field(default_factory=list)
    # The pages of each tab control matched across the versions that are the same
    # page (by position), in after-uid order: the panel's frame pairs.
    frame_pairs: list[FramePairs] = field(default_factory=list)

    def claim_control(
        self, uid_before: str | None, uid_after: str | None
    ) -> PanelChange | None:
        """The panel change of the control pair ``(uid_before, uid_after)``
        (a ``None`` side for an added or removed control), removed from the diff."""
        return self.controls.pop((uid_before, uid_after), None)

    def remaining(self) -> list[PanelChange]:
        """Every change nobody claimed, controls first."""
        return [*self.controls.values(), *self.others]


@dataclass(frozen=True)
class _Placed:
    """One object of a panel: what it is, where it is placed (the picture's
    coordinates) and the tab pages it is inside. ``local`` is its rect as stored
    (in its pane's content frame, or its container's): what a move is read from,
    so a window's move or size and a pane's scroll move nothing. ``kind`` is
    CONTROL for a control and an indicator alike."""

    kind: PanelKind
    obj: ParsedFPObject
    rect: Rect
    path: PagePath

    @property
    def local(self) -> Rect:
        return stored_rect(self.obj.bounds)

    @property
    def uid(self) -> str:
        return self.obj.uid

    @property
    def change_kind(self) -> PanelKind:
        """The kind a change to this object carries."""
        if isinstance(self.obj, ParsedFPControl) and self.obj.is_indicator:
            return PanelKind.INDICATOR
        return self.kind


def _placed(placement: Placement) -> list[_Placed]:
    out: list[_Placed] = []
    for box in placement.boxes:
        obj = box.obj
        for cls, kind in _OBJECT_KINDS:
            if isinstance(obj, cls):
                out.append(_Placed(kind, obj, box.bounds, box.path))
                break
    for grouper in placement.groupers:
        out.append(
            _Placed(
                PanelKind.GROUP,
                grouper.grouper,
                grouper.bounds,
                grouper.path,
            )
        )
    return out


_OBJECT_KINDS: tuple[
    tuple[
        type[ParsedFPControl | ParsedFPLabel | ParsedFPDecoration | ParsedFPSubPanel],
        PanelKind,
    ],
    ...,
] = (
    (ParsedFPControl, PanelKind.CONTROL),
    (ParsedFPLabel, PanelKind.FREE_LABEL),
    (ParsedFPDecoration, PanelKind.DECORATION),
    (ParsedFPSubPanel, PanelKind.SUBPANEL),
)


def _origin(rect: Rect) -> tuple[int, int]:
    return (round(rect[0]), round(rect[1]))


def _size(rect: Rect) -> tuple[int, int]:
    return (round(rect[2] - rect[0]), round(rect[3] - rect[1]))


# ── the comparison ────────────────────────────────────────────────────────


def _shape_word(deco: ParsedFPDecoration) -> str:
    """The shape the evidence settles for the decoration, else what the file
    gives (its picture id) and that it is not decoded."""
    shape = decoration_shape(deco.image_res_id)
    if shape is not None:
        return shape.value
    return f"(shape {deco.image_res_id} not decoded)"


def _label_of(placed: _Placed, same_shape: bool = False) -> str:
    """The name a change reads by. ``same_shape``: another decoration of the
    panel is the same shape, so this one also names its place."""
    obj = placed.obj
    if isinstance(obj, ParsedFPControl):
        return obj.name or "(unnamed)"
    if isinstance(obj, ParsedFPLabel):
        return lvnet_literal_token(obj.text)
    if isinstance(obj, ParsedFPDecoration):
        word = _shape_word(obj)
        return f"{word} at {_origin(placed.rect)}" if same_shape else word
    if isinstance(obj, ParsedFPGrouper):
        return f"of {len(obj.objects)} objects"
    label = obj.label
    return lvnet_literal_token(label.text) if label is not None else "(unnamed)"


def _shape_counts(objects: list[_Placed]) -> Counter[str]:
    return Counter(
        _shape_word(p.obj) for p in objects if isinstance(p.obj, ParsedFPDecoration)
    )


def _fallback_keys(kind: PanelKind) -> list:
    """The keys an object of ``kind`` is matched by after its uid."""

    def uid(p: _Placed) -> object:
        return p.uid or None

    if kind == PanelKind.CONTROL:
        return [uid, lambda p: p.obj.name or None]  # type: ignore[union-attr]
    if kind == PanelKind.FREE_LABEL:
        return [uid, lambda p: p.obj.text or None]  # type: ignore[union-attr]
    if kind == PanelKind.DECORATION:
        return [
            uid,
            lambda p: (p.obj.image_res_id, p.obj.bounds),  # type: ignore[union-attr]
        ]
    return [uid]


class _Comparison:
    """The comparison of two panels: every placed object correlated, then the
    changes read off each pair."""

    def __init__(
        self,
        panel_a: ParsedFrontPanel,
        panel_b: ParsedFrontPanel,
        preset: Sequence[tuple[str, str]],
        terminals_a: frozenset[str],
        terminals_b: frozenset[str],
        default_pairs: frozenset[tuple[str, str]],
    ) -> None:
        self.place_a = place_panel(panel_a)
        self.place_b = place_panel(panel_b)
        self.objects_a = _placed(self.place_a)
        self.objects_b = _placed(self.place_b)
        self.terminals_a = terminals_a
        self.terminals_b = terminals_b
        self.default_pairs = default_pairs
        self.shapes_a = _shape_counts(self.objects_a)
        self.shapes_b = _shape_counts(self.objects_b)
        self.controls_a = _controls_of(self.objects_a)
        self.controls_b = _controls_of(self.objects_b)
        self.pairs: list[tuple[_Placed, _Placed]] = []
        self.only_a: list[_Placed] = []
        self.only_b: list[_Placed] = []
        self._correlate(preset)
        # a tab control's uid on the before side -> its uid on the after side
        self.tab_map = {
            a.uid: b.uid
            for a, b in self.pairs
            if isinstance(a.obj, ParsedFPControl) and a.obj.tab_pages
        }
        self.result = PanelDiff()
        self.result.frame_pairs = sorted(
            (
                FramePairs(
                    a.uid,
                    b.uid,
                    [
                        (i, i)
                        for i in range(
                            min(len(a.obj.tab_pages), len(b.obj.tab_pages))  # type: ignore[union-attr]
                        )
                    ],
                )
                for a, b in self.pairs
                if isinstance(a.obj, ParsedFPControl) and a.obj.tab_pages
            ),
            key=lambda fp: fp.after,
        )

    def _correlate(self, preset: Sequence[tuple[str, str]]) -> None:
        """Match the objects of the two panels. A control the block diagram has a
        terminal for was already decided by the terminal pass (a pair in
        ``preset``, or added or removed): the panel pass never matches it again."""
        by_uid_a = {p.uid: p for p in self.objects_a if p.kind == PanelKind.CONTROL}
        by_uid_b = {p.uid: p for p in self.objects_b if p.kind == PanelKind.CONTROL}
        preset_pairs = [
            (by_uid_a[a], by_uid_b[b])
            for a, b in preset
            if a in by_uid_a and b in by_uid_b
        ]
        used_a = {id(a) for a, _ in preset_pairs}
        used_b = {id(b) for _, b in preset_pairs}
        self.pairs.extend(preset_pairs)
        for kind in (
            PanelKind.CONTROL,
            PanelKind.FREE_LABEL,
            PanelKind.DECORATION,
            PanelKind.GROUP,
            PanelKind.SUBPANEL,
        ):
            free_a = [
                p for p in self.objects_a if p.kind == kind and id(p) not in used_a
            ]
            free_b = [
                p for p in self.objects_b if p.kind == kind and id(p) not in used_b
            ]
            decided_a = [p for p in free_a if self._decided(p, self.terminals_a)]
            decided_b = [p for p in free_b if self._decided(p, self.terminals_b)]
            pairs, only_a, only_b = correlate_by_keys(
                [p for p in free_a if p not in decided_a],
                [p for p in free_b if p not in decided_b],
                _fallback_keys(kind),
            )
            self.pairs.extend(pairs)
            self.only_a.extend([*only_a, *decided_a])
            self.only_b.extend([*only_b, *decided_b])

    @staticmethod
    def _decided(placed: _Placed, terminals: frozenset[str]) -> bool:
        return placed.kind == PanelKind.CONTROL and placed.uid in terminals

    def run(self) -> PanelDiff:
        for placed in self.only_b:
            self._added(placed)
        for placed in self.only_a:
            self._removed(placed)
        for a, b in self.pairs:
            self._modified(a, b)
        return self.result

    @staticmethod
    def _name(placed: _Placed, shapes: Counter[str]) -> str:
        obj = placed.obj
        same = isinstance(obj, ParsedFPDecoration) and shapes[_shape_word(obj)] > 1
        return _label_of(placed, same)

    # ── added / removed ───────────────────────────────────────────────────

    def _put(self, change: PanelChange, key: tuple[str | None, str | None]) -> None:
        if change.kind in (PanelKind.CONTROL, PanelKind.INDICATOR):
            self.result.controls[key] = change
        else:
            self.result.others.append(change)

    def _added(self, placed: _Placed) -> None:
        self._put(
            PanelChange(
                placed.change_kind,
                "added",
                f"fp:{placed.uid}",
                placed.uid,
                self._name(placed, self.shapes_b),
                placed.change_kind.word,
                bounds=placed.rect,
                location_after=page_location(placed.path, self.controls_b) or None,
            ),
            (None, placed.uid),
        )

    def _removed(self, placed: _Placed) -> None:
        self._put(
            PanelChange(
                placed.change_kind,
                "removed",
                f"fp:{placed.uid}",
                placed.uid,
                self._name(placed, self.shapes_a),
                placed.change_kind.word,
                bounds_before=placed.rect,
                location_before=page_location(placed.path, self.controls_a) or None,
            ),
            (placed.uid, None),
        )

    # ── a matched pair ────────────────────────────────────────────────────

    def _modified(self, a: _Placed, b: _Placed) -> None:
        facts: list[str] = []
        obj_a, obj_b = a.obj, b.obj
        if isinstance(obj_a, ParsedFPControl) and isinstance(obj_b, ParsedFPControl):
            if a.uid not in self.terminals_a and b.uid not in self.terminals_b:
                facts.extend(
                    identity_details(
                        (obj_a.name, obj_b.name),
                        (type_text(obj_a), type_text(obj_b)),
                        (
                            (obj_a.caption, obj_a.caption_visible),
                            (obj_b.caption, obj_b.caption_visible),
                        ),
                    )
                )
            if not self._default_compared(a, b):
                default = default_fact(obj_a, obj_b)
                if default is not None:
                    facts.append(default)
        if isinstance(obj_a, ParsedFPLabel) and isinstance(obj_b, ParsedFPLabel):
            if obj_a.text != obj_b.text:
                shown = transition(
                    lvnet_literal_token(obj_a.text), lvnet_literal_token(obj_b.text)
                )
                facts.append(f"text {shown}")
        if (
            isinstance(obj_a, ParsedFPDecoration)
            and isinstance(obj_b, ParsedFPDecoration)
            and obj_a.image_res_id != obj_b.image_res_id
        ):
            facts.append("shape changed")
        stored_a, stored_b = a.local, b.local
        looks_from = len(facts)
        if _origin(stored_a) != _origin(stored_b):
            facts.append(f"moved {transition(_origin(stored_a), _origin(stored_b))}")
        if _size(stored_a) != _size(stored_b):
            facts.append(f"resized {transition(_size(stored_a), _size(stored_b))}")
        facts.extend(colour_facts(object_colours(obj_a), object_colours(obj_b)))
        looks = len(facts) - looks_from
        if obj_a.starts_hidden != obj_b.starts_hidden:
            facts.append(
                "starts hidden" if obj_b.starts_hidden else "no longer starts hidden"
            )
        facts.extend(self._page_move(a, b))
        if isinstance(obj_a, ParsedFPControl) and isinstance(obj_b, ParsedFPControl):
            self._pages(a, b, obj_a, obj_b)
            self._fields(a, b, obj_a, obj_b)
        if facts:
            self._put(
                PanelChange(
                    b.change_kind,
                    "modified",
                    f"fp:{b.uid}",
                    b.uid,
                    self._name(b, self.shapes_b),
                    b.change_kind.word,
                    detail="; ".join(facts),
                    bounds=b.rect,
                    bounds_before=a.rect,
                    location_after=page_location(b.path, self.controls_b) or None,
                    location_before=page_location(a.path, self.controls_a) or None,
                    cosmetic=looks == len(facts),
                ),
                (a.uid, b.uid),
            )

    def _default_compared(self, a: _Placed, b: _Placed) -> bool:
        """Whether the caller already compares this pair's default value (the
        connector pane's terminal)."""
        return (a.uid, b.uid) in self.default_pairs

    def _page_move(self, a: _Placed, b: _Placed) -> list[str]:
        """The ``tab page`` fact: the object sits on another page than before (a
        before-side tab control is read as its matched after-side control)."""
        path_a = tuple((self.tab_map.get(uid, uid), index) for uid, index in a.path)
        if path_a == b.path:
            return []
        return [
            "tab page "
            + transition(
                page_names(a.path, self.controls_a) or "(none)",
                page_names(b.path, self.controls_b) or "(none)",
            )
        ]

    def _pages(
        self, a: _Placed, b: _Placed, tab_a: ParsedFPControl, tab_b: ParsedFPControl
    ) -> None:
        """Added, removed and renamed pages of a matched tab control."""
        for page in page_changes(tab_a, tab_b):
            self.result.others.append(self._page_change(a, b, page))

    @staticmethod
    def _page_change(a: _Placed, b: _Placed, page: PageChange) -> PanelChange:
        index = page.index
        before = lvnet_literal_token(page.before) if page.before is not None else ""
        after = lvnet_literal_token(page.after) if page.after is not None else ""
        if page.before is not None and page.after is not None:
            change, uid, owner, label = "modified", f"fp:{b.uid}:{index}", b, after
            detail: str | None = "renamed " + transition(before, after)
        elif page.after is not None:
            change, uid, owner, label = "added", f"fp:{b.uid}:{index}", b, after
            detail = None
        else:
            change, uid, owner, label = "removed", f"fp:{a.uid}:{index}", a, before
            detail = None
        return PanelChange(
            PanelKind.TAB_PAGE,
            change,
            uid,
            owner.uid,
            label,
            PanelKind.TAB_PAGE.word,
            detail=detail,
            bounds=None if change == "removed" else b.rect,
            bounds_before=None if change == "added" else a.rect,
            location_after=None
            if page.after is None
            else (FrameStep(b.uid, index, (page.after,)),),
            location_before=None
            if page.before is None
            else (FrameStep(a.uid, index, (page.before,)),),
        )

    # ── cluster fields ────────────────────────────────────────────────────

    def _fields(
        self,
        a: _Placed,
        b: _Placed,
        ctrl_a: ParsedFPControl,
        ctrl_b: ParsedFPControl,
    ) -> None:
        """One change per added, removed or modified field of a matched control. A
        field change points at the field's own box, placed where the picture draws
        its cluster's fields. A field of an array's element (or of a refnum's data)
        points at the whole control: the change applies to every element."""
        for fc in field_changes(
            ctrl_a,
            ctrl_b,
            defaults=not self._default_compared(a, b),
            box_a=_field_box(ctrl_a, a.rect),
            box_b=_field_box(ctrl_b, b.rect),
        ):
            self.result.others.append(
                PanelChange(
                    PanelKind.FIELD,
                    fc.change,
                    f"fp:{b.uid}/{fc.field.uid}",
                    fc.field.uid,
                    fc.label,
                    PanelKind.FIELD.word,
                    detail=fc.detail,
                    bounds=fc.rect,
                    bounds_before=fc.rect_before,
                    cosmetic=fc.cosmetic,
                    location_after=None
                    if fc.change == "removed"
                    else (page_location(b.path, self.controls_b) or None),
                    location_before=None
                    if fc.change == "added"
                    else (page_location(a.path, self.controls_a) or None),
                )
            )


def _field_box(ctrl: ParsedFPControl, rect: Rect) -> Rect:
    """The box ``ctrl``'s field changes are placed in: where the picture draws a
    cluster's fields (below its label), else the control's whole box."""
    if ctrl.control_type != "stdClust":
        return rect
    return control_value_bounds(ctrl, resolve_glyph(ctrl, Theme()), rect)


def _controls_of(objects: list[_Placed]) -> dict[str, ParsedFPControl]:
    return {p.uid: p.obj for p in objects if isinstance(p.obj, ParsedFPControl)}


def diff_panels(
    panel_a: ParsedFrontPanel | None,
    panel_b: ParsedFrontPanel | None,
    *,
    preset: Sequence[tuple[str, str]] = (),
    terminals_a: frozenset[str] = frozenset(),
    terminals_b: frozenset[str] = frozenset(),
    default_pairs: frozenset[tuple[str, str]] = frozenset(),
) -> PanelDiff:
    """The changes between two front panels. ``preset`` pairs controls the caller
    already correlated (as ``(uid before, uid after)``, the block-diagram
    terminals'); ``terminals_a`` / ``terminals_b`` are the uids of the controls that
    are block-diagram terminals, whose name, type and caption the terminal diff
    reports and which the panel never correlates again. ``default_pairs`` are the
    pairs whose default value the caller compares (the connector pane's). A side
    without a panel gives no changes."""
    if panel_a is None or panel_b is None:
        return PanelDiff()
    return _Comparison(
        panel_a, panel_b, preset, terminals_a, terminals_b, default_pairs
    ).run()
