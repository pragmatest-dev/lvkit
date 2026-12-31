"""The configuration a node stores, as named fields with their values: the settings a
Timed Loop's or Timed Sequence's Input Node keeps from its dialog, and the values the
controls of an Express VI's saved copy hold.

The diff compares two versions of it field by field (``diff.configuration``), and the
diagram's hover box lists an Input Node's (``render.input_node``). lvnet and describe
write the same stored values as one cluster value (``configuration_text`` of
``timed_structure`` and ``lvnet_express_configuration``).
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from ..models import LVType, StructuredValue, TimingField, XDataNodeRole, unique_names
from . import timed_structure
from .express_vi import ExpressConfiguration
from .lvnet_value_write import value_text
from .models import AnyGraphNode, PrimitiveNode, VINode
from .netlist_value import pane_holds_type_default, pane_type_default
from .timed_structure import (
    DataNodeState,
    TimedOwner,
    stored_beside_timing,
    stored_timing,
    timing_field_of,
)
from .type_default_value import holds_default_value


@dataclass(frozen=True)
class ConfiguredField:
    """One setting of a node: its name, its type and the value it holds (``None``
    when lvkit does not read the type's default and the file stores no value).
    ``offered`` is whether the node has an input for it, and ``wired`` whether that
    input is wired: the wire's value is then used, not the stored one."""

    name: str
    lv_type: LVType | None
    value: StructuredValue
    offered: bool = False
    wired: bool = False

    @property
    def text(self) -> str:
        """The value as every view writes it."""
        return value_text(self.value, self.lv_type)

    @property
    def holds_default(self) -> bool:
        """Whether the value is the default of its type."""
        return pane_holds_type_default(
            self.value, self.lv_type
        ) or holds_default_value(self.value, self.lv_type)


@dataclass(frozen=True)
class NodeConfiguration:
    """The settings a node stores, in stored order. ``unreadable`` is why they could
    not be read, when they could not (``fields`` is then empty), and ``stored`` the
    bytes the file holds for them, when lvkit has those."""

    fields: tuple[ConfiguredField, ...]
    unreadable: str | None = None
    stored: str | None = None


def node_configuration(
    node: AnyGraphNode, owner: TimedOwner | None, wired: Collection[str]
) -> NodeConfiguration | None:
    """The configuration ``node`` stores: an Input Node's settings (``owner`` is the
    structure a data node belongs to) or an Express VI call's; ``None`` for a node
    that stores none. ``wired`` holds the id of every terminal a wire goes into."""
    if isinstance(node, VINode) and node.express_vi is not None:
        return _express_configuration(node.express_vi)
    if (
        owner is not None
        and owner.role is XDataNodeRole.INPUT
        and isinstance(node, PrimitiveNode)
    ):
        wired_fields = {
            timing_field_of(terminal)
            for terminal in node.terminals
            if terminal.direction == "input" and terminal.id in wired
        }
        return _input_node_configuration(
            timed_structure.read_state(node), wired_fields
        )
    return None


def _express_configuration(stored: ExpressConfiguration) -> NodeConfiguration:
    """The controls of an Express VI's copy; one the copy saves no value for holds its
    type's default."""
    return NodeConfiguration(
        tuple(
            ConfiguredField(
                name=name,
                lv_type=control.lv_type,
                value=(
                    pane_type_default(control.lv_type)
                    if control.value is None
                    else control.value
                ),  # type: ignore[arg-type]
            )
            for name, control in stored.by_name()
        ),
        unreadable=stored.unreadable,
    )


def _input_node_configuration(
    state: DataNodeState, wired: Collection[TimingField | None]
) -> NodeConfiguration | None:
    """The fields of the ``Timing`` cluster an Input Node stores, then the settings it
    keeps beside it. The Error input is not a setting, so it counts as not offered."""
    if state.unreadable is not None:
        return NodeConfiguration((), state.unreadable, state.stored)
    timing = stored_timing(state)
    if timing is None:
        return None
    offered = timing.offered - {TimingField.ERROR}
    timing_fields = timing.lv_type.fields or []
    keys = unique_names(f.name for f in timing_fields)
    fields = [
        ConfiguredField(
            name=key,
            lv_type=field.type,
            value=timing.held[key],
            offered=place in offered,
            wired=place in wired,
        )
        for place, (field, key) in enumerate(
            zip(timing_fields, keys, strict=True), start=1
        )
        if key in timing.held
    ]
    fields += [
        ConfiguredField(name=name, lv_type=lv_type, value=value)
        for name, value, lv_type in stored_beside_timing(state)
    ]
    return NodeConfiguration(tuple(fields))
