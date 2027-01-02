"""Which terminal of a node in one version of a VI is which in the other version.

The node pass (terminals added and removed) and the wire pass (what each input is
wired from) both ask here, so a terminal that only moved down because another was
shown above it is the same terminal in both.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from ..diff.correlate import correlate_by_keys
from ..models import Terminal
from ..parser.constants import NAMED_ROW_NODE_CLASSES
from .models import AnyGraphNode, PrimitiveNode
from .op_walk import _terminal_display_name, correlate_property_terminals

_TerminalKey = Callable[[Terminal], object | None]


def _by_position(terminal: Terminal) -> object:
    return terminal.direction, terminal.index


def _by_shown_field(terminal: Terminal) -> object:
    return terminal.direction, terminal.xtunnel_id


def _by_row_name(terminal: Terminal) -> object | None:
    name = terminal.field_path or _terminal_display_name(terminal)
    return (terminal.direction, name) if name else None


def _terminal_keys(node: AnyGraphNode, is_data_node: bool) -> list[_TerminalKey]:
    """What tells the terminals of a matched node apart in both versions, the
    strongest first: the connector position; for a data node of a Timed Loop or
    Timed Sequence the number of the field the terminal shows; for a node whose rows
    name what they carry (Bundle / Unbundle By Name, an Event Data Node, a Property
    Node) that name, then the position, so a renamed field is still the same
    terminal."""
    if is_data_node:
        return [_by_shown_field]
    if node.node_type in NAMED_ROW_NODE_CLASSES:
        return [_by_row_name, _by_position]
    return [_by_position]


def _stored_choices(node: AnyGraphNode) -> dict[str, object]:
    """What the file stores for the field or property each row of ``node`` is set to,
    by terminal id: a field's number in its cluster, a property's codes. Empty for a
    node without such rows."""
    if node.node_type not in NAMED_ROW_NODE_CLASSES:
        return {}
    choices: dict[str, object] = {
        t.id: t.nmux_field_index
        for t in node.terminals
        if t.nmux_field_index is not None
    }
    if isinstance(node, PrimitiveNode):
        for prop, terminal in correlate_property_terminals(
            node.properties, node.terminals, node.property_value_terminal_ids
        ):
            if terminal is not None:
                choices[terminal.id] = tuple(s.code for s in prop.segments)
    return choices


@dataclass(frozen=True)
class TerminalDelta:
    """The terminals one matched node gained and lost."""

    added: list[Terminal]
    removed: list[Terminal]

    def __bool__(self) -> bool:
        return bool(self.added or self.removed)

    @property
    def text(self) -> str:
        """``+field, -param``: each terminal by its resolved name, or
        ``direction[index]`` when it has none."""
        return ", ".join(
            [f"+{_label(t)}" for t in self.added]
            + [f"-{_label(t)}" for t in self.removed]
        )


def _label(terminal: Terminal) -> str:
    return _terminal_display_name(terminal) or f"{terminal.direction}[{terminal.index}]"


@dataclass
class TerminalMatching:
    """The terminals of every matched node, paired. ``before_index`` gives, for each
    terminal of the after version, the position its counterpart has in the before
    version (a terminal with none has a key no before terminal has), so both
    versions' wire ends are compared in the before version's positions."""

    before_index: dict[str, object] = field(default_factory=dict)

    def add(
        self, before: AnyGraphNode, after: AnyGraphNode, is_data_node: bool
    ) -> TerminalDelta:
        """Pair the terminals of one matched node; what it gained and lost. A row set
        to another field or property is one lost and one gained: its name and its
        stored choice both differ. A field that was only renamed keeps its number, and
        one that only moved in its cluster keeps its name."""
        pairs, removed, added = correlate_by_keys(
            before.terminals, after.terminals, _terminal_keys(after, is_data_node)
        )
        chosen_before, chosen_after = _stored_choices(before), _stored_choices(after)
        for old, new in pairs:
            names = {_by_row_name(old), _by_row_name(new)}
            choices = {chosen_before.get(old.id), chosen_after.get(new.id)}
            if None not in names | choices and len(names) == len(choices) == 2:
                removed.append(old)
                added.append(new)
                continue
            self.before_index[new.id] = old.index
        for new in added:
            self.before_index[new.id] = ("added", new.index)
        return TerminalDelta(added, removed)

    def index_before(self, terminal_id: str, index: int | None) -> object:
        """The position of an after-version terminal in the before version."""
        return self.before_index.get(terminal_id, index)
