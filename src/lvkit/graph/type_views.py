"""The views of a type: the type a wire carries, and the member walk views share."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from typing import Any

from ..models import LVType, LVTypeKind


def map_members(lv_type: LVType, fn: Callable[[LVType], LVType]) -> LVType:
    """``lv_type`` with ``fn`` applied to the types it holds: an element, a value
    and a cluster's fields. The same object when ``fn`` changes none of them."""
    changes: dict[str, Any] = {}
    if lv_type.element_type is not None:
        element = fn(lv_type.element_type)
        if element is not lv_type.element_type:
            changes["element_type"] = element
    if lv_type.value_type is not None:
        value = fn(lv_type.value_type)
        if value is not lv_type.value_type:
            changes["value_type"] = value
    if lv_type.kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF) and lv_type.fields:
        fields = [
            f if f.type is None else dataclasses.replace(f, type=fn(f.type))
            for f in lv_type.fields
        ]
        if any(new.type is not old.type for new, old in zip(fields, lv_type.fields)):
            changes["fields"] = fields
    return dataclasses.replace(lv_type, **changes) if changes else lv_type


def wire_view(lv_type: LVType) -> LVType:
    """The type a wire carries for ``lv_type``, a control's or constant's type.

    A wire carries a ring's number, not its items, and a reference without the
    record its control stores beside the type: the ring becomes its number type
    and the reference's own record goes, reaching into cluster fields, array and
    reference elements and a map's value. A type with neither comes back
    unchanged (the same object)."""
    own: dict[str, Any] = {}
    if lv_type.kind == LVTypeKind.RING:
        own.update(kind=LVTypeKind.PRIMITIVE, values=None)
    if lv_type.refnum_tag is not None:
        own["refnum_tag"] = None
    if own:
        lv_type = dataclasses.replace(lv_type, **own)
    members = map_members(lv_type, wire_view)
    return lv_type if members is lv_type else members
