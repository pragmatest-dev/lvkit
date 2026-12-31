"""Which settings of a node's stored configuration differ between two versions of a
VI: an Input Node's stored state or the values of an Express VI's controls, compared
field by field.

A cluster is compared by its fields (``Outer.Inner``), an array of clusters by its
size (``Outer size``) and each element (``Outer[0]``), and every other value as a
whole.
"""

from __future__ import annotations

from ..graph.lvnet_value_write import value_text
from ..graph.netlist_value import pane_holds_type_default
from ..graph.node_configuration import NodeConfiguration
from ..models import LVType, LVTypeKind, StructuredValue, unique_names
from .text import transition

_NO_LABEL = "(no label)"
_MISSING = "(none)"

# The place of a value in a configuration: the pieces of the name it is shown by
# (``("Outer", "[0]", ".Inner")``), so an array's size is not taken for a field
# named ``Outer size``.
_Path = tuple[str, ...]

# Each value of a configuration by its place -> (text, holds its default).
_Leaves = dict[_Path, tuple[str, bool]]


def configuration_changes(
    before: NodeConfiguration | None, after: NodeConfiguration | None
) -> list[str]:
    """``name: old → new`` for each setting that differs, in the after side's
    stored order, then the settings only the before side has. A setting one side
    does not have is listed only when it does not hold its type's default. A node
    that stores no configuration (``None``) has no settings. When either side
    could not be read, the one entry says so (nothing when both say the same)."""
    reasons = [
        config.unreadable if config is not None else None for config in (before, after)
    ]
    if any(reason is not None for reason in reasons):
        return _not_compared(*reasons)
    old, new = _leaves(before), _leaves(after)
    changes: list[str] = []
    for path in [*new, *(p for p in old if p not in new)]:
        name = "".join(path)
        was, now = old.get(path), new.get(path)
        if was is not None and now is not None:
            if was[0] != now[0]:
                changes.append(f"{name}: {transition(was[0], now[0])}")
        elif was is not None and not was[1]:
            changes.append(f"{name}: {transition(was[0], _MISSING)}")
        elif now is not None and not now[1]:
            changes.append(f"{name}: {transition(_MISSING, now[0])}")
    return changes


def _not_compared(before: str | None, after: str | None) -> list[str]:
    if before == after:
        return []
    sides = [
        f"{side} not read ({reason})"
        for side, reason in (("before", before), ("after", after))
        if reason is not None
    ]
    return [f"configuration not compared: {', '.join(sides)}"]


def _display_names(names: list[str]) -> list[str]:
    """Field labels as one line each, still distinct."""
    return unique_names(" ".join(name.splitlines()) or _NO_LABEL for name in names)


def _leaves(configuration: NodeConfiguration | None) -> _Leaves:
    leaves: _Leaves = {}
    if configuration is None:
        return leaves
    fields = configuration.fields
    names = _display_names([field.name for field in fields])
    for name, field in zip(names, fields, strict=True):
        _add_leaves(leaves, (name,), field.value, field.lv_type)
    return leaves


def _add_leaves(
    leaves: _Leaves, path: _Path, value: StructuredValue, lv_type: LVType | None
) -> None:
    if lv_type is not None:
        if lv_type.kind is LVTypeKind.CLUSTER and isinstance(value, dict):
            _add_field_leaves(leaves, path, value, lv_type)
            return
        element = lv_type.element_type
        if (
            isinstance(value, list)
            and element is not None
            and element.kind is LVTypeKind.CLUSTER
        ):
            leaves[(*path, " size")] = (str(len(value)), not value)
            for index, item in enumerate(value):
                _add_leaves(leaves, (*path, f"[{index}]"), item, element)
            return
    leaves[path] = (
        value_text(value, lv_type),
        pane_holds_type_default(value, lv_type),
    )


def _add_field_leaves(
    leaves: _Leaves, path: _Path, value: dict, lv_type: LVType
) -> None:
    fields = lv_type.fields or []
    keys = unique_names(field.name for field in fields)
    names = _display_names([field.name for field in fields])
    for key, name, field in zip(keys, names, fields, strict=True):
        if key in value:
            _add_leaves(leaves, (*path, f".{name}"), value[key], field.type)
