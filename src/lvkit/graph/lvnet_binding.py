"""What a position's source is, in lvnet text: the rules for a constant.

A constant is written inline, as ``= <value>`` on the terminal it feeds, unless it
has a line of its own (spec §10.1).
"""

from __future__ import annotations


def needs_constant_line(
    label: str | None, label_visible: bool, wire_count: int
) -> bool:
    """Whether a constant has a line of its own: it has a shown label, or it feeds
    more than one wire. Any other constant is written inline, where it is used."""
    return bool(label and label_visible) or wire_count > 1
