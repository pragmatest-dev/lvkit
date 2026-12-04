"""The defaults a ``.ctl`` records, as typed values on the control's own type.

A control file is the control, so what its front panel records for the control
belongs to its type: a ring's items (``_control_ring_type``), the saved default of
the control (``control_saved_default``), and the cluster a new element of an array
of clusters holds (``LVType.element_default``, from the array control's template).
A part the file records no default for holds the type's own default.
"""

from __future__ import annotations

import dataclasses

from ..models import LVType, LVTypeKind, ScalarValue, StructuredValue
from ..parser.models import ParsedFPControl
from .construction import _control_ring_type
from .control_default import default_for, saved_default
from .netlist_value import pane_type_default
from .type_default_value import holds_default_value


def _cluster_parts(
    cluster: LVType, children: list[ParsedFPControl]
) -> dict[str, StructuredValue] | None:
    """The cluster's saved parts by field name, read from its field controls
    (matched to the fields by label): each part as the file records it, a nested
    cluster by its own fields, an array by the elements its control saves. None
    when no field records a default."""
    by_name = {c.name: c for c in children}
    parts: dict[str, StructuredValue] = {}
    for field in cluster.fields or []:
        child = by_name.get(field.name)
        part: StructuredValue = None
        if child is not None and field.type is not None:
            if field.type.kind == LVTypeKind.CLUSTER:
                part = _cluster_parts(field.type, child.children)
            elif field.type.kind == LVTypeKind.ARRAY:
                value, structured = default_for(child, field.type)
                part = saved_default(field.type, value, structured)  # type: ignore[assignment]
                if part is None and child.element_values:
                    part = [v for v in child.element_values if isinstance(v, str)]
            else:
                part = default_for(child, field.type)[0]
        parts[field.name] = part
    if all(part is None for part in parts.values()):
        return None
    return parts


def control_saved_default(
    ctrl: ParsedFPControl | None, lv_type: LVType | None
) -> ScalarValue | StructuredValue:
    """The saved default of ``ctrl``, of type ``lv_type``, as a typed value: what
    the file stores; for a cluster that stores none, the cluster its field controls
    record; a control with no stored default holds the type's own default. None
    only for a default the file stores that lvkit cannot decode."""
    if ctrl is None or lv_type is None:
        return None
    value, structured = default_for(ctrl, lv_type)
    saved = saved_default(lv_type, value, structured)
    if saved is not None:
        return saved
    if lv_type.kind == LVTypeKind.CLUSTER:
        assembled = _cluster_parts(lv_type, ctrl.children)
        if assembled is not None:
            return assembled
    if ctrl.default_raw is None and ctrl.default_value is None:
        return pane_type_default(lv_type)
    return None


def with_element_defaults(
    lv_type: LVType | None, ctrl: ParsedFPControl
) -> LVType | None:
    """``lv_type`` with, for each array of clusters in it, the cluster a new element
    holds when that differs from the cluster's own default, read from the array
    control's template (the field controls it holds). A cluster pairs its fields
    with the control's field controls the way ``_control_ring_type`` does."""
    if lv_type is None:
        return None
    if lv_type.kind == LVTypeKind.ARRAY:
        element = lv_type.element_type
        if element is None or element.kind != LVTypeKind.CLUSTER:
            return lv_type
        element = with_element_defaults(element, ctrl)
        template = _cluster_parts(element, ctrl.children) if element else None
        if template is not None and holds_default_value(template, element):
            template = None
        return dataclasses.replace(
            lv_type, element_type=element, element_default=template
        )
    if lv_type.kind == LVTypeKind.CLUSTER:
        children = ctrl.children or []
        if not lv_type.fields or len(children) != len(lv_type.fields):
            return lv_type
        fields = [
            dataclasses.replace(f, type=with_element_defaults(f.type, child))
            for f, child in zip(lv_type.fields, children)
        ]
        return dataclasses.replace(lv_type, fields=fields)
    return lv_type


def control_file_type(
    root: LVType, ctrl: ParsedFPControl
) -> tuple[LVType, ScalarValue | StructuredValue]:
    """The type of a control file's own control and its saved default: the type
    with the ring items and array templates the control records, and the default
    typed by it."""
    typed = _control_ring_type(root, ctrl) or root
    typed = with_element_defaults(typed, ctrl) or typed
    return typed, control_saved_default(ctrl, typed)
