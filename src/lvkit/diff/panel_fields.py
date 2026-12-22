"""The fields of a cluster control compared across two versions: added, removed,
renamed, retyped and moved ones, field by field through nested clusters.

What LabVIEW represents: a cluster owns its elements (``ParsedFPControl.children``),
each saved with a uid and a label; a field's place is in the cluster's own space
(``cluster_geom``), not the panel's.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..parser.layout import Rect
from ..parser.models import ParsedFPControl
from .correlate import correlate_by_keys
from .text import default_fact, identity_details, transition, type_text


@dataclass(frozen=True)
class FieldChange:
    """One changed field: ``field`` is the field of the version the change points
    at (before for a removed field), ``label`` its ``cluster.field`` path.
    ``rect`` / ``rect_before`` are the field's own box in the panel, after and
    before (the cluster's box when the heap has no geometry for the field);
    ``cosmetic`` is True when every fact of the change is a move or a resize."""

    field: ParsedFPControl
    change: str  # added | removed | modified
    label: str
    detail: str | None = None
    rect: Rect | None = None
    rect_before: Rect | None = None
    cosmetic: bool = False


def _origin(rect: Rect) -> tuple[int, int]:
    return (round(rect[0]), round(rect[1]))


def _size(rect: Rect) -> tuple[int, int]:
    return (round(rect[2] - rect[0]), round(rect[3] - rect[1]))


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


def _placed_rects(control: ParsedFPControl, box: Rect | None) -> dict[str, Rect]:
    """A cluster's fields' value rects by field name, placed in ``box`` (the
    cluster's own box in the panel) by the one uniform scale ``ClusterGeom``
    defines; empty without a box or geometry."""
    geom = control.cluster_geom
    if geom is None or box is None or geom.width <= 0 or geom.height <= 0:
        return {}
    scale = min((box[2] - box[0]) / geom.width, (box[3] - box[1]) / geom.height)
    rects: dict[str, Rect] = {}
    for field_geom in geom.fields:
        x1, y1, x2, y2 = field_geom.value_rect
        rects.setdefault(
            field_geom.name,
            (
                box[0] + scale * x1,
                box[1] + scale * y1,
                box[0] + scale * x2,
                box[1] + scale * y2,
            ),
        )
    return rects


def field_changes(
    parent_a: ParsedFPControl,
    parent_b: ParsedFPControl,
    path: str | None = None,
    defaults: bool = True,
    box_a: Rect | None = None,
    box_b: Rect | None = None,
) -> list[FieldChange]:
    """The changes of ``parent_b``'s fields against ``parent_a``'s, correlated by
    uid then label (added, then removed, then each matched field and its own
    fields). ``defaults`` is False when the caller already compares the cluster's
    default value as a whole. ``box_a`` / ``box_b`` are the clusters' boxes in the
    panel, where each change's field box is placed."""
    path = path if path is not None else parent_b.name or "(unnamed)"
    pairs, only_a, only_b = correlate_by_keys(
        list(parent_a.children),
        list(parent_b.children),
        [lambda f: f.uid or None, lambda f: f.name or None],
    )
    geom_a, geom_b = _field_rects(parent_a), _field_rects(parent_b)
    placed_a, placed_b = _placed_rects(parent_a, box_a), _placed_rects(parent_b, box_b)
    out: list[FieldChange] = [
        FieldChange(f, "added", f"{path}.{f.name}", rect=placed_b.get(f.name, box_b))
        for f in only_b
    ]
    out.extend(
        FieldChange(
            f, "removed", f"{path}.{f.name}", rect_before=placed_a.get(f.name, box_a)
        )
        for f in only_a
    )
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
        if defaults and (default := default_fact(field_a, field_b)) is not None:
            facts.append(default)
        substantive = len(facts)
        rect_a, rect_b = geom_a.get(field_a.name), geom_b.get(field_b.name)
        if rect_a is not None and rect_b is not None:
            if _origin(rect_a) != _origin(rect_b):
                facts.append(f"moved {transition(_origin(rect_a), _origin(rect_b))}")
            if _size(rect_a) != _size(rect_b):
                facts.append(f"resized {transition(_size(rect_a), _size(rect_b))}")
        field_box_a = placed_a.get(field_a.name, box_a)
        field_box_b = placed_b.get(field_b.name, box_b)
        if facts:
            out.append(
                FieldChange(
                    field_b,
                    "modified",
                    label,
                    "; ".join(facts),
                    rect=field_box_b,
                    rect_before=field_box_a,
                    cosmetic=substantive == 0,
                )
            )
        out.extend(
            field_changes(field_a, field_b, label, defaults, field_box_a, field_box_b)
        )
    return out
