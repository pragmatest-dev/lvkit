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
from ..render.glyphs.nodes.local_rect import scale_local
from .correlate import correlate_by_keys
from .text import default_fact, identity_details, transition, type_text


@dataclass(frozen=True)
class FieldChange:
    """One changed field: ``field`` is the field of the version the change points
    at (before for a removed field), ``label`` its ``cluster.field`` path.
    ``rect`` / ``rect_before`` are the field's own box in the panel, after and
    before. A field with no box of its own has its cluster's: the heap has no
    geometry for it, or its cluster is an array's element (or a refnum's data), where
    it has the whole array's (refnum's) box, as the change applies to every element;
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
    """A cluster's fields' value rects by field name, placed in ``box`` (where the
    panel draws the cluster's fields). Empty without a box or geometry, for a
    control that is not a cluster (an array's or refnum's geometry is its element's
    or data's), and when a shown field has no geometry: the picture then draws the
    fields as rows, not at their stored places."""
    geom = control.cluster_geom
    if control.control_type != "stdClust" or geom is None or box is None:
        return {}
    local = _field_rects(control)
    if any(f.name not in local for f in control.children if not f.starts_hidden):
        return {}
    placed = {
        name: scale_local(rect, (geom.width, geom.height), box)
        for name, rect in local.items()
    }
    return {name: rect for name, rect in placed.items() if rect is not None}


def field_changes(
    parent_a: ParsedFPControl,
    parent_b: ParsedFPControl,
    path: str | None = None,
    defaults: bool = True,
    box_a: Rect | None = None,
    box_b: Rect | None = None,
    placed_a: bool = True,
    placed_b: bool = True,
) -> list[FieldChange]:
    """The changes of ``parent_b``'s fields against ``parent_a``'s, correlated by
    uid then label (added, then removed, then each matched field and its own
    fields). ``defaults`` is False when the caller already compares the cluster's
    default value as a whole. ``box_a`` / ``box_b`` are the boxes in the panel of
    ``parent_a`` / ``parent_b``. With ``placed_a`` / ``placed_b`` the box is the
    cluster's own and each field is placed in it; without, the box is that of an
    enclosing control, and every field (and nested field) has it."""
    path = path if path is not None else parent_b.name or "(unnamed)"
    pairs, only_a, only_b = correlate_by_keys(
        list(parent_a.children),
        list(parent_b.children),
        [lambda f: f.uid or None, lambda f: f.name or None],
    )
    geom_a, geom_b = _field_rects(parent_a), _field_rects(parent_b)
    rects_a = _placed_rects(parent_a, box_a if placed_a else None)
    rects_b = _placed_rects(parent_b, box_b if placed_b else None)
    out: list[FieldChange] = [
        FieldChange(f, "added", f"{path}.{f.name}", rect=rects_b.get(f.name, box_b))
        for f in only_b
    ]
    out.extend(
        FieldChange(
            f, "removed", f"{path}.{f.name}", rect_before=rects_a.get(f.name, box_a)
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
        field_box_a = rects_a.get(field_a.name, box_a)
        field_box_b = rects_b.get(field_b.name, box_b)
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
            field_changes(
                field_a,
                field_b,
                label,
                defaults,
                field_box_a,
                field_box_b,
                placed_a=field_a.name in rects_a,
                placed_b=field_b.name in rects_b,
            )
        )
    return out
