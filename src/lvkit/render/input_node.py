"""The lines a Timed Loop's or Timed Sequence's Input Node shows in its hover box."""

from __future__ import annotations

from ..graph.node_configuration import NodeConfiguration


def input_node_lines(configuration: NodeConfiguration | None) -> tuple[str, ...]:
    """What an Input Node is set to, one ``name: value`` line per setting: each
    setting the node has an input for and each other one that does not hold its
    type's default. A wired one reads ``wired``, because the wire's value is used."""
    if configuration is None:
        return ()
    if configuration.unreadable is not None:
        return (f"settings not read: {configuration.unreadable}",)
    return tuple(
        f"{field.name}: {'wired' if field.wired else field.text}"
        for field in configuration.fields
        if field.wired or field.offered or not field.holds_default
    )
