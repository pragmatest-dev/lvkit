"""The configuration a node stores, as named fields with their values: the settings a
Timed Loop's or Timed Sequence's Input Node keeps from its dialog, and the values the
controls of an Express VI's saved copy hold.

lvnet writes the same configuration as one cluster value (``configuration_text`` of
``timed_structure`` and ``lvnet_express_configuration``). The diff compares it field by
field and the diagram's hover box lists it, so both read it here.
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
from .timed_structure import DataNodeState, TimedOwner, stored_timing


@dataclass(frozen=True)
class ConfiguredField:
    """One setting of a node: its name, its type and the value it holds (``None``
    when lvkit does not read the type's default and the file stores no value)."""

    name: str
    lv_type: LVType | None
    value: StructuredValue

    @property
    def text(self) -> str:
        """The value as every view writes it."""
        return value_text(self.value, self.lv_type)

    @property
    def holds_default(self) -> bool:
        """Whether the value is the default of its type."""
        return pane_holds_type_default(self.value, self.lv_type)


@dataclass(frozen=True)
class NodeConfiguration:
    """The settings a node stores, in stored order. ``unreadable`` is why they could
    not be read, when they could not (``fields`` is then empty)."""

    fields: tuple[ConfiguredField, ...]
    unreadable: str | None = None


def node_configuration(
    node: AnyGraphNode, owner: TimedOwner | None
) -> NodeConfiguration | None:
    """The configuration ``node`` stores: an Input Node's settings (``owner`` is the
    structure a data node belongs to) or an Express VI call's; ``None`` for a node
    that stores none."""
    if isinstance(node, VINode) and node.express_vi is not None:
        return _express_configuration(node.express_vi)
    if (
        owner is not None
        and owner.role is XDataNodeRole.INPUT
        and isinstance(node, PrimitiveNode)
    ):
        return _input_node_configuration(timed_structure.read_state(node))
    return None


def _express_configuration(stored: ExpressConfiguration) -> NodeConfiguration:
    """The controls of an Express VI's copy; one the copy saves no value for holds its
    type's default."""
    names = unique_names(c.name for c in stored.controls)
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
            for name, control in zip(names, stored.controls, strict=True)
        ),
        unreadable=stored.unreadable,
    )


def _input_node_configuration(state: DataNodeState) -> NodeConfiguration | None:
    """The fields of the ``Timing`` cluster an Input Node stores. The rest of its state
    says which inputs it shows and which are wired; the node's terminals, each with
    the number of the field it shows, and their wires say the same."""
    if state.unreadable is not None:
        return NodeConfiguration((), unreadable=state.unreadable)
    timing = stored_timing(state)
    if timing is None:
        return None
    fields = timing.lv_type.fields or []
    return NodeConfiguration(
        tuple(
            ConfiguredField(name=key, lv_type=field.type, value=timing.held[key])
            for field, key in zip(
                fields, unique_names(f.name for f in fields), strict=True
            )
            if key in timing.held
        )
    )


def input_node_settings(
    node: PrimitiveNode, wired: Collection[TimingField]
) -> list[str]:
    """What an Input Node is set to, one ``name: value`` line per setting: each field
    the node offers as an input and each other field that does not hold its type's
    default. A field in ``wired`` reads ``wired``, because the wire's value is used,
    not the stored one. The Error input is not a setting, so it is listed only when
    its stored value is not the default."""
    state = timed_structure.read_state(node)
    configuration = _input_node_configuration(state)
    timing = stored_timing(state)
    if configuration is None:
        return []
    if configuration.unreadable is not None or timing is None:
        return [f"not read: {configuration.unreadable}"]
    offered = timing.offered - {TimingField.ERROR}
    places = {
        key: place
        for place, key in enumerate(
            unique_names(f.name for f in timing.lv_type.fields or []), start=1
        )
    }
    lines = []
    for field in configuration.fields:
        place = places[field.name]
        if place in wired:
            lines.append(f"{field.name}: wired")
        elif place in offered or not field.holds_default:
            lines.append(f"{field.name}: {field.text}")
    return lines
