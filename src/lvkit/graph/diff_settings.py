"""What changed in a node's or structure's settings between two versions of a VI.

The settings are the ones the netlist carries (``netlist_models`` settings
classes): a Compound Arithmetic node's mode, a loop's stop condition and parallel
options, a case's Case Insensitive Match, a Feedback Node's delay and initializer,
a shift register's initializer, a Shared Variable's path. Each is compared by
value, so a difference in any of them makes the node or structure modified. Two are
not compared here (``compared_settings``): a configuration, which
``diff.configuration`` compares field by field, and the structure a data node belongs
to, which LabVIEW decides by the structure's own uid.
"""

from __future__ import annotations

from ..diff.text import transition
from .border_kind import BorderKind
from .lvnet_settings import changed_settings
from .netlist_diff_helpers import compared_settings
from .netlist_models import (
    NetlistFeedback,
    NetlistInstance,
    NetlistItem,
    NetlistModule,
    NetlistScope,
    NodeSettings,
)

# One item that carries settings: a node, a structure or a Feedback Node.
SettingsHolder = NetlistInstance | NetlistScope | NetlistFeedback


def settings_changes(
    before: NodeSettings | None, after: NodeSettings | None
) -> list[str]:
    """``name: old → new`` for each setting whose value differs between two settings
    of one kind."""
    return [
        f"{name}: {transition(old, new)}"
        for name, old, new in changed_settings(before, after)
    ]


def _entries(item: SettingsHolder) -> list[tuple[str, NodeSettings | None]]:
    """The ``(what, settings)`` of each place ``item`` has settings: itself, and
    for a structure each of its shift registers (``shift register 0``)."""
    entries: list[tuple[str, NodeSettings | None]] = [
        ("", compared_settings(item.settings))
    ]
    if isinstance(item, NetlistScope):
        registers = [
            t for t in item.terminals if t.net.kind is BorderKind.SHIFT_REGISTER
        ]
        entries += [
            (f"shift register {k}", register.shift_state)
            for k, register in enumerate(registers)
        ]
    return entries


def settings_change_text(before: SettingsHolder, after: SettingsHolder) -> str:
    """``mode: and → or``-style text of every setting that differs between two
    versions of one node or structure, a configuration aside, joined by ``; ``
    (empty when none)."""
    changed: list[str] = []
    old = dict(_entries(before))
    for what, settings in _entries(after):
        if what not in old:
            continue
        for text in settings_changes(old[what], settings):
            changed.append(f"{what} {text}" if what else text)
    return "; ".join(changed)


def holders_by_uid(module: NetlistModule) -> dict[str, SettingsHolder]:
    """Every node, structure and Feedback Node of ``module`` by its uid."""
    holders: dict[str, SettingsHolder] = {}

    def walk(items: list[NetlistItem]) -> None:
        for item in items:
            if isinstance(item, NetlistInstance | NetlistFeedback):
                holders[item.uid] = item
            elif isinstance(item, NetlistScope):
                holders[item.uid] = item
                for frame in item.frames:
                    walk(frame.body)

    walk(module.body)
    return holders
