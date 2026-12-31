"""Which settings of a node's stored configuration differ between two versions of a
VI: an Input Node's stored state or the values of an Express VI's controls, compared
field by field.

A cluster is compared by its fields (``Outer.Inner``), an array of clusters by its
size (``Outer size``) and each element (``Outer[0]``), and every other value as a
whole.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..graph.lvnet_value_write import value_text
from ..graph.netlist_value import pane_holds_type_default
from ..graph.node_configuration import NodeConfiguration
from ..models import LVType, LVTypeKind, StructuredValue, unique_names
from .text import transition

_NO_LABEL = "(no label)"
_MISSING = "(none)"
# Said of a stored value whose input is wired: the wire's value is used instead.
_NOT_USED = " (wired, not used)"

# The place of a value in a configuration: the pieces of the name it is shown by
# (``("Outer", "[0]", ".Inner")``), so an array's size is not taken for a field
# named ``Outer size``.
_Path = tuple[str, ...]


@dataclass(frozen=True)
class _Leaf:
    """One value of a configuration: its text, whether it is its type's default, and
    whether the input of its setting is wired."""

    text: str
    is_default: bool
    wired: bool

    @property
    def shown(self) -> str:
        return self.text + _NOT_USED if self.wired else self.text


_Leaves = dict[_Path, _Leaf]


def configuration_changes(
    before: NodeConfiguration | None, after: NodeConfiguration | None
) -> list[str]:
    """``name: old → new`` for each setting that differs, in the after side's
    stored order, then the settings only the before side has. A setting one side
    does not have is listed only when it does not hold its type's default. A stored
    value says when its input is wired, as the wire's value is used instead. A node
    that stores no configuration (``None``) has no settings. When either side could
    not be read, the one entry says so (``_not_compared``)."""
    unreadable = [
        (side, config)
        for side, config in (("before", before), ("after", after))
        if config is not None and config.unreadable is not None
    ]
    if unreadable:
        return _not_compared(unreadable)
    old, new = _leaves(before), _leaves(after)
    changes: list[str] = []
    for path in [*new, *(p for p in old if p not in new)]:
        name = "".join(path)
        was, now = old.get(path), new.get(path)
        if was is not None and now is not None:
            if was.text != now.text:
                changes.append(f"{name}: {transition(was.shown, now.shown)}")
        elif was is not None and not was.is_default:
            changes.append(f"{name}: {transition(was.shown, _MISSING)}")
        elif now is not None and not now.is_default:
            changes.append(f"{name}: {transition(_MISSING, now.shown)}")
    return changes


def _not_compared(unreadable: list[tuple[str, NodeConfiguration]]) -> list[str]:
    """The entry for a configuration that could not be read in the versions
    ``unreadable`` names. Two unreadable ones are compared by the bytes the file
    holds: the same bytes are the same settings. When lvkit has no bytes (an Express
    VI's copy) nothing is known to differ, and each copy that could not be read is a
    problem of the VI that holds it, reported when that VI is loaded."""
    if len(unreadable) == 2:
        (_, before), (_, after) = unreadable
        if before.stored == after.stored:
            return []
    sides = "; ".join(f"{side}: {config.unreadable}" for side, config in unreadable)
    return [f"configuration not compared ({sides})"]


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
        _add_leaves(leaves, (name,), field.value, field.lv_type, field.wired)
    return leaves


def _add_leaves(
    leaves: _Leaves,
    path: _Path,
    value: StructuredValue,
    lv_type: LVType | None,
    wired: bool,
) -> None:
    if lv_type is not None:
        if lv_type.kind is LVTypeKind.CLUSTER and isinstance(value, dict):
            _add_field_leaves(leaves, path, value, lv_type, wired)
            return
        element = lv_type.element_type
        if (
            isinstance(value, list)
            and element is not None
            and element.kind is LVTypeKind.CLUSTER
        ):
            leaves[(*path, " size")] = _Leaf(str(len(value)), not value, wired)
            for index, item in enumerate(value):
                _add_leaves(leaves, (*path, f"[{index}]"), item, element, wired)
            return
    leaves[path] = _Leaf(
        value_text(value, lv_type), pane_holds_type_default(value, lv_type), wired
    )


def _add_field_leaves(
    leaves: _Leaves, path: _Path, value: dict, lv_type: LVType, wired: bool
) -> None:
    fields = lv_type.fields or []
    keys = unique_names(field.name for field in fields)
    names = _display_names([field.name for field in fields])
    for key, name, field in zip(keys, names, fields, strict=True):
        if key in value:
            _add_leaves(leaves, (*path, f".{name}"), value[key], field.type, wired)
