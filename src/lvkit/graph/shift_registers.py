"""How a loop's shift registers pair up: the left register terminals and the
right ones, in the order the loop lists them, match by position."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TypeVar

_T = TypeVar("_T")


def pair_by_position(
    lefts: Sequence[_T], rights: Sequence[_T]
) -> list[tuple[_T, _T | None]]:
    """Each left shift register with the right one at the same position
    (``None`` when the loop has fewer right registers than left)."""
    return [
        (left, rights[i] if i < len(rights) else None) for i, left in enumerate(lefts)
    ]


def group_by_depth(
    lefts: Sequence[_T], rights: Sequence[_T], depth_of: Callable[[_T], int]
) -> list[tuple[list[_T], _T | None]]:
    """Each shift register's left elements with its right terminal. A register of
    depth ``n`` has ``n`` left elements (``depth_of`` its right terminal), listed
    one after another; a left with no right terminal is a register of depth 1."""
    groups: list[tuple[list[_T], _T | None]] = []
    at = 0
    while at < len(lefts):
        right = rights[len(groups)] if len(groups) < len(rights) else None
        depth = max(depth_of(right), 1) if right is not None else 1
        groups.append((list(lefts[at : at + depth]), right))
        at += depth
    return groups
