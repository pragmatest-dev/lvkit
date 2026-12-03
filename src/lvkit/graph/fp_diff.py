"""Diff two versions of a front panel: what changed on the panel itself.

What LabVIEW represents: a front panel owns objects (controls and indicators with
their cluster fields, free labels, decorations, groupers, tab controls with their
pages, Subpanels), each saved with a uid; a tab page has none (the file keeps only
its caption and colours), so pages are matched by position inside their tab
control. A control is also a block-diagram terminal when it has one; the VI diff
correlates those once (``graph.diff._terminal_changes``) and hands the pairs in, so
a control is never correlated twice.

This module compares the panels and returns plain :class:`PanelChange` values; the
VI diff turns them into its ``ElementChange`` rows (``graph.diff``), merging a
control's panel facts into its terminal's change. A panel's cosmetic changes
(moved, resized, recoloured) are changes: a position is compared in the space of
the object's holder (a pane, a grouper or a tab page), so moving a grouper is one
change, not one per object in it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from ..parser.layout import Rect
from ..parser.models import (
    ParsedFPControl,
    ParsedFPDecoration,
    ParsedFPGrouper,
    ParsedFPLabel,
    ParsedFPObject,
    ParsedFPPart,
    ParsedFPSubPanel,
    ParsedFrontPanel,
)
from ..render.front_panel.controls.base import stored_rect
from ..render.front_panel.controls.tab import PagePath
from ..render.front_panel.geometry import build_boxes, build_groupers
from .diff_correlate import correlate_by_keys
from .diff_frames import FramePairs, FrameStep, Location
from .render_lvnet import lvnet_literal_token

# The kinds of panel change besides a control's (``terminal``): the strings of
# ``ElementChange.kind``.
KIND_CONTROL = "terminal"
KIND_FIELD = "field"
KIND_FREE_LABEL = "free_label"
KIND_DECORATION = "decoration"
KIND_GROUPER = "grouper"
KIND_TAB_PAGE = "tab_page"
KIND_SUBPANEL = "subpanel"

PANEL_KINDS = frozenset(
    {
        KIND_CONTROL,
        KIND_FIELD,
        KIND_FREE_LABEL,
        KIND_DECORATION,
        KIND_GROUPER,
        KIND_TAB_PAGE,
        KIND_SUBPANEL,
    }
)

_ARROW = "→"


def transition(old: object, new: object) -> str:
    """``old → new``, the form every change detail reads in."""
    return f"{old} {_ARROW} {new}"


def type_text(control: ParsedFPControl) -> str:
    """A control's LabVIEW type as the diff shows it."""
    return control.lv_type.type_descriptor() if control.lv_type else "Any"


def caption_text(caption: str | None, visible: bool) -> str:
    """A control's caption as the diff shows it: the quoted text (``hidden`` when
    it is set but not shown), or ``(none)``."""
    if caption is None:
        return "(none)"
    quoted = lvnet_literal_token(caption)
    return quoted if visible else f"hidden {quoted}"


def identity_details(
    name: tuple[str | None, str | None],
    type_label: tuple[str, str],
    caption: tuple[tuple[str | None, bool], tuple[str | None, bool]],
) -> list[str]:
    """What changed in a control's name, type and caption, as ``old → new``
    parts (before, after) -- the facts a block-diagram terminal and a panel-only
    control are both diffed by."""
    parts: list[str] = []
    (name_a, name_b), (type_a, type_b) = name, type_label
    if type_a != type_b and name_a != name_b:
        parts.append(transition(f"{name_a} : {type_a}", f"{name_b} : {type_b}"))
    elif type_a != type_b:
        parts.append(transition(type_a, type_b))
    elif name_a != name_b:
        parts.append(transition(name_a, name_b))
    if caption[0] != caption[1]:
        shown = transition(caption_text(*caption[0]), caption_text(*caption[1]))
        parts.append(f"caption {shown}")
    return parts


@dataclass(frozen=True)
class PanelChange:
    """One change on a front panel. ``uid`` is unique among a diff's changes
    (``fp:`` and the panel uids); ``fp_uid`` is the object's own uid on the side
    the change points at. ``bounds`` / ``bounds_before`` are the object's rect in
    window coordinates (the panel picture's), after and before; a cluster field
    carries its control's. ``location_after`` / ``location_before`` are the tab
    pages the object is inside, outermost first."""

    kind: str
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
    """One object of a panel: what it is, where it is placed (window
    coordinates), the tab pages it is inside and whether it starts hidden by its
    own bit."""

    kind: str
    obj: ParsedFPObject
    rect: Rect
    path: PagePath

    @property
    def uid(self) -> str:
        return self.obj.uid


def _placed(panel: ParsedFrontPanel) -> list[_Placed]:
    out: list[_Placed] = []
    for box in build_boxes(panel, window_frame=False):
        obj = box.obj
        if isinstance(obj, ParsedFPControl):
            out.append(_Placed(KIND_CONTROL, obj, box.bounds, box.path))
        elif isinstance(obj, ParsedFPLabel):
            out.append(_Placed(KIND_FREE_LABEL, obj, box.bounds, box.path))
        elif isinstance(obj, ParsedFPDecoration):
            out.append(_Placed(KIND_DECORATION, obj, box.bounds, box.path))
        elif isinstance(obj, ParsedFPSubPanel):
            out.append(_Placed(KIND_SUBPANEL, obj, box.bounds, box.path))
    for grouper in build_groupers(panel):
        out.append(_Placed(KIND_GROUPER, grouper.grouper, grouper.bounds, grouper.path))
    return out


def _stored(obj: ParsedFPObject) -> Rect:
    return stored_rect(obj.bounds)


def _origin(rect: Rect) -> tuple[int, int]:
    return (round(rect[0]), round(rect[1]))


def _size(rect: Rect) -> tuple[int, int]:
    return (round(rect[2] - rect[0]), round(rect[3] - rect[1]))


def _hidden(obj: ParsedFPObject) -> bool:
    if isinstance(obj, ParsedFPControl | ParsedFPLabel | ParsedFPDecoration):
        return obj.starts_hidden
    if isinstance(obj, ParsedFPGrouper | ParsedFPSubPanel):
        return obj.starts_hidden
    return False


# ── colours ───────────────────────────────────────────────────────────────

_ColourKey = tuple[object, ...]


def _part_colours(
    parts: Sequence[ParsedFPPart], prefix: tuple[object, ...] = ()
) -> dict[_ColourKey, tuple[str, str | None]]:
    """The literal colours of ``parts`` (and their sub-parts and states), by the
    part's place: ``{place: (which colour, #RRGGBB or None)}`` for each colour the
    heap records."""
    out: dict[_ColourKey, tuple[str, str | None]] = {}
    for index, part in enumerate(parts):
        place = (*prefix, part.part_id, part.part_class, index)
        for which, value in (
            ("foreground", part.fg_color),
            ("background", part.bg_color),
            ("text", part.text_color),
        ):
            out[(*place, which)] = (which, value)
        for state_index, state in enumerate(part.states):
            for which, value in (
                ("foreground", state.fg_color),
                ("background", state.bg_color),
            ):
                out[(*place, "state", state_index, which)] = (which, value)
        out.update(_part_colours(part.parts, place))
    return out


def _colour_detail(
    before: dict[_ColourKey, tuple[str, str | None]],
    after: dict[_ColourKey, tuple[str, str | None]],
) -> str | None:
    """``colour`` facts where a colour both versions record differs, each
    ``<which> colour #A → #B`` once."""
    seen: list[str] = []
    for key, (which, old) in before.items():
        new = after.get(key)
        if new is None or new[1] == old:
            continue
        text = f"{which} colour {transition(old or 'default', new[1] or 'default')}"
        if text not in seen:
            seen.append(text)
    return ", ".join(seen) if seen else None


def _object_colours(obj: ParsedFPObject) -> dict[_ColourKey, tuple[str, str | None]]:
    if isinstance(obj, ParsedFPControl):
        return _part_colours(obj.parts)
    if isinstance(obj, ParsedFPLabel | ParsedFPDecoration):
        return {
            ("fg",): ("foreground", obj.fg_color),
            ("bg",): ("background", obj.bg_color),
        }
    if isinstance(obj, ParsedFPSubPanel):
        return _part_colours(obj.parts)
    return {}


# ── tab pages ─────────────────────────────────────────────────────────────


def _page_names(path: PagePath, controls: dict[str, ParsedFPControl]) -> str:
    names: list[str] = []
    for uid, index in path:
        tab = controls.get(uid)
        if tab is not None and index < len(tab.tab_pages):
            names.append(lvnet_literal_token(tab.tab_pages[index].name))
        else:
            names.append(str(index))
    return " > ".join(names)


def _location(path: PagePath, controls: dict[str, ParsedFPControl]) -> Location:
    steps: list[FrameStep] = []
    for uid, index in path:
        tab = controls.get(uid)
        name = (
            tab.tab_pages[index].name
            if tab is not None and index < len(tab.tab_pages)
            else str(index)
        )
        steps.append(FrameStep(uid, index, (name,)))
    return tuple(steps)


# ── the comparison ────────────────────────────────────────────────────────


def _label_of(placed: _Placed) -> str:
    obj = placed.obj
    if isinstance(obj, ParsedFPControl):
        return obj.name or "(unnamed)"
    if isinstance(obj, ParsedFPLabel):
        return lvnet_literal_token(obj.text)
    if isinstance(obj, ParsedFPDecoration):
        return f"shape {obj.image_res_id}"
    if isinstance(obj, ParsedFPGrouper):
        return f"{len(obj.objects)} objects"
    label = obj.label
    return lvnet_literal_token(label.text) if label is not None else "(unnamed)"


def _element_of(placed: _Placed) -> str:
    obj = placed.obj
    if isinstance(obj, ParsedFPControl):
        return "indicator" if obj.is_indicator else "control"
    return {
        KIND_FREE_LABEL: "free label",
        KIND_DECORATION: "decoration",
        KIND_GROUPER: "grouper",
        KIND_SUBPANEL: "subpanel",
    }[placed.kind]


def _fallback_keys(kind: str) -> list:
    """The keys an object of ``kind`` is matched by after its uid."""

    def uid(p: _Placed) -> object:
        return p.uid or None

    if kind == KIND_CONTROL:
        return [uid, lambda p: p.obj.name or None]  # type: ignore[union-attr]
    if kind == KIND_FREE_LABEL:
        return [uid, lambda p: p.obj.text or None]  # type: ignore[union-attr]
    if kind == KIND_DECORATION:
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
    ) -> None:
        self.objects_a = _placed(panel_a)
        self.objects_b = _placed(panel_b)
        self.terminals_a = terminals_a
        self.terminals_b = terminals_b
        self.controls_a = {
            p.uid: p.obj  # type: ignore[misc]
            for p in self.objects_a
            if isinstance(p.obj, ParsedFPControl)
        }
        self.controls_b = {
            p.uid: p.obj  # type: ignore[misc]
            for p in self.objects_b
            if isinstance(p.obj, ParsedFPControl)
        }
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
        by_uid_a = {p.uid: p for p in self.objects_a if p.kind == KIND_CONTROL}
        by_uid_b = {p.uid: p for p in self.objects_b if p.kind == KIND_CONTROL}
        preset_pairs = [
            (by_uid_a[a], by_uid_b[b])
            for a, b in preset
            if a in by_uid_a and b in by_uid_b
        ]
        used_a = {id(a) for a, _ in preset_pairs}
        used_b = {id(b) for _, b in preset_pairs}
        self.pairs.extend(preset_pairs)
        for kind in (
            KIND_CONTROL,
            KIND_FREE_LABEL,
            KIND_DECORATION,
            KIND_GROUPER,
            KIND_SUBPANEL,
        ):
            pairs, only_a, only_b = correlate_by_keys(
                [p for p in self.objects_a if p.kind == kind and id(p) not in used_a],
                [p for p in self.objects_b if p.kind == kind and id(p) not in used_b],
                _fallback_keys(kind),
            )
            self.pairs.extend(pairs)
            self.only_a.extend(only_a)
            self.only_b.extend(only_b)

    def run(self) -> PanelDiff:
        for placed in self.only_b:
            self._added(placed)
        for placed in self.only_a:
            self._removed(placed)
        for a, b in self.pairs:
            self._modified(a, b)
        return self.result

    # ── added / removed ───────────────────────────────────────────────────

    def _put(self, change: PanelChange, key: tuple[str | None, str | None]) -> None:
        if change.kind == KIND_CONTROL:
            self.result.controls[key] = change
        else:
            self.result.others.append(change)

    def _added(self, placed: _Placed) -> None:
        self._put(
            PanelChange(
                placed.kind,
                "added",
                f"fp:{placed.uid}",
                placed.uid,
                _label_of(placed),
                _element_of(placed),
                bounds=placed.rect,
                location_after=_location(placed.path, self.controls_b) or None,
            ),
            (None, placed.uid),
        )

    def _removed(self, placed: _Placed) -> None:
        self._put(
            PanelChange(
                placed.kind,
                "removed",
                f"fp:{placed.uid}",
                placed.uid,
                _label_of(placed),
                _element_of(placed),
                bounds_before=placed.rect,
                location_before=_location(placed.path, self.controls_a) or None,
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
        stored_a, stored_b = _stored(obj_a), _stored(obj_b)
        if _origin(stored_a) != _origin(stored_b):
            facts.append(f"moved {transition(_origin(stored_a), _origin(stored_b))}")
        if _size(stored_a) != _size(stored_b):
            facts.append(f"resized {transition(_size(stored_a), _size(stored_b))}")
        colour = _colour_detail(_object_colours(obj_a), _object_colours(obj_b))
        if colour is not None:
            facts.append(colour)
        if _hidden(obj_a) != _hidden(obj_b):
            facts.append(
                "starts hidden" if _hidden(obj_b) else "no longer starts hidden"
            )
        facts.extend(self._page_move(a, b))
        if isinstance(obj_a, ParsedFPControl) and isinstance(obj_b, ParsedFPControl):
            self._pages(a, b, obj_a, obj_b)
            self._fields(a, b, obj_a, obj_b)
        if facts:
            self._put(
                PanelChange(
                    a.kind,
                    "modified",
                    f"fp:{b.uid}",
                    b.uid,
                    _label_of(b),
                    _element_of(b),
                    detail="; ".join(facts),
                    bounds=b.rect,
                    bounds_before=a.rect,
                    location_after=_location(b.path, self.controls_b) or None,
                    location_before=_location(a.path, self.controls_a) or None,
                ),
                (a.uid, b.uid),
            )

    def _page_move(self, a: _Placed, b: _Placed) -> list[str]:
        """The ``tab page`` fact: the object sits on another page than before (a
        before-side tab control is read as its matched after-side control)."""
        path_a = tuple((self.tab_map.get(uid, uid), index) for uid, index in a.path)
        if path_a == b.path:
            return []
        return [
            "tab page "
            + transition(
                _page_names(a.path, self.controls_a) or "(none)",
                _page_names(b.path, self.controls_b) or "(none)",
            )
        ]

    def _pages(
        self, a: _Placed, b: _Placed, tab_a: ParsedFPControl, tab_b: ParsedFPControl
    ) -> None:
        """Added, removed and renamed pages of a matched tab control, matched by
        position."""
        pages_a, pages_b = tab_a.tab_pages, tab_b.tab_pages
        for index in range(max(len(pages_a), len(pages_b))):
            page_a = pages_a[index] if index < len(pages_a) else None
            page_b = pages_b[index] if index < len(pages_b) else None
            uid = f"fp:{b.uid}:{index}"
            if page_a is not None and page_b is not None:
                if page_a.name == page_b.name:
                    continue
                self.result.others.append(
                    PanelChange(
                        KIND_TAB_PAGE,
                        "modified",
                        uid,
                        b.uid,
                        lvnet_literal_token(page_b.name),
                        "tab page",
                        detail="renamed "
                        + transition(
                            lvnet_literal_token(page_a.name),
                            lvnet_literal_token(page_b.name),
                        ),
                        bounds=b.rect,
                        bounds_before=a.rect,
                        location_after=(FrameStep(b.uid, index, (page_b.name,)),),
                        location_before=(FrameStep(a.uid, index, (page_a.name,)),),
                    )
                )
            elif page_b is not None:
                self.result.others.append(
                    PanelChange(
                        KIND_TAB_PAGE,
                        "added",
                        uid,
                        b.uid,
                        lvnet_literal_token(page_b.name),
                        "tab page",
                        bounds=b.rect,
                        location_after=(FrameStep(b.uid, index, (page_b.name,)),),
                    )
                )
            elif page_a is not None:
                self.result.others.append(
                    PanelChange(
                        KIND_TAB_PAGE,
                        "removed",
                        f"fp:{a.uid}:{index}",
                        a.uid,
                        lvnet_literal_token(page_a.name),
                        "tab page",
                        bounds_before=a.rect,
                        location_before=(FrameStep(a.uid, index, (page_a.name,)),),
                    )
                )

    # ── cluster fields ────────────────────────────────────────────────────

    def _fields(
        self,
        a: _Placed,
        b: _Placed,
        ctrl_a: ParsedFPControl,
        ctrl_b: ParsedFPControl,
    ) -> None:
        self._field_pairs(a, b, ctrl_a, ctrl_b, ctrl_b.name or "(unnamed)")

    def _field_pairs(
        self,
        a: _Placed,
        b: _Placed,
        parent_a: ParsedFPControl,
        parent_b: ParsedFPControl,
        path: str,
    ) -> None:
        pairs, only_a, only_b = correlate_by_keys(
            list(parent_a.children),
            list(parent_b.children),
            [lambda f: f.uid or None, lambda f: f.name or None],
        )
        geom_a = _field_rects(parent_a)
        geom_b = _field_rects(parent_b)
        for field_b in only_b:
            self._field_change(a, b, field_b, f"{path}.{field_b.name}", "added")
        for field_a in only_a:
            self._field_change(a, b, field_a, f"{path}.{field_a.name}", "removed")
        for field_a, field_b in pairs:
            label = f"{path}.{field_b.name}"
            facts = identity_details(
                (field_a.name, field_b.name),
                (type_text(field_a), type_text(field_b)),
                (
                    (field_a.caption, field_a.caption_visible),
                    (field_b.caption, field_b.caption_visible),
                ),
            )
            rect_a, rect_b = geom_a.get(field_a.name), geom_b.get(field_b.name)
            if rect_a is not None and rect_b is not None:
                if _origin(rect_a) != _origin(rect_b):
                    facts.append(
                        f"moved {transition(_origin(rect_a), _origin(rect_b))}"
                    )
                if _size(rect_a) != _size(rect_b):
                    facts.append(f"resized {transition(_size(rect_a), _size(rect_b))}")
            if facts:
                self._field_change(a, b, field_b, label, "modified", "; ".join(facts))
            self._field_pairs(a, b, field_a, field_b, label)

    def _field_change(
        self,
        a: _Placed,
        b: _Placed,
        target: ParsedFPControl,
        label: str,
        change: str,
        detail: str | None = None,
    ) -> None:
        """A field change points at its cluster control's box (a field's own
        place is in the control's own space)."""
        self.result.others.append(
            PanelChange(
                KIND_FIELD,
                change,
                f"fp:{b.uid}/{target.uid}",
                target.uid,
                label,
                "cluster field",
                detail=detail,
                bounds=None if change == "removed" else b.rect,
                bounds_before=None if change == "added" else a.rect,
                location_after=None
                if change == "removed"
                else (_location(b.path, self.controls_b) or None),
                location_before=None
                if change == "added"
                else (_location(a.path, self.controls_a) or None),
            )
        )


def _field_rects(control: ParsedFPControl) -> dict[str, Rect]:
    """A cluster's fields' value rects by field name, in the cluster's own space
    (empty when the heap has no geometry)."""
    geom = control.cluster_geom
    if geom is None:
        return {}
    rects: dict[str, Rect] = {}
    for field_geom in geom.fields:
        rects.setdefault(field_geom.name, field_geom.value_rect)
    return rects


def diff_panels(
    panel_a: ParsedFrontPanel | None,
    panel_b: ParsedFrontPanel | None,
    *,
    preset: Sequence[tuple[str, str]] = (),
    terminals_a: frozenset[str] = frozenset(),
    terminals_b: frozenset[str] = frozenset(),
) -> PanelDiff:
    """The changes between two front panels. ``preset`` pairs controls the caller
    already correlated (as ``(uid before, uid after)``, the block-diagram
    terminals'); ``terminals_a`` / ``terminals_b`` are the uids of the controls that
    are block-diagram terminals, whose name, type and caption the terminal diff
    reports. A side without a panel gives no changes."""
    if panel_a is None or panel_b is None:
        return PanelDiff()
    return _Comparison(panel_a, panel_b, preset, terminals_a, terminals_b).run()
