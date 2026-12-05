"""A node's Terminal lines (spec §3): ``in|out <terminal> : <type> [= <source> |
unwired]``, one terminal per line, in index order across both directions, and a
structure's, whose ``<terminal>`` is its bare terminal id (``in0``, ``selector``,
§8).

``<terminal>`` is ``'<name>'``, ``@k`` or ``'<name>'@k``; a Bundle / Unbundle By
Name element inside a nested cluster is named by its path, ``'Support'.'Action'@4``.
``@k``, the terminal's index on its node, is written when the name is empty or
repeats among the node's terminals in its direction, on every element and every
Property / Invoke Node row, and after a gap in the lines written (an unwired ``Void``
slot has no line; a hidden terminal's line is verbose-only, ``(hidden=True)``). A
line without ``@k`` has the index of the previous line written plus one, and the
first line index 0, so every index is recoverable from either mode.

The writer (``plan_terminals``, ``terminal_token``, ``terminal_line_text``) and the
reader (``lvnet_terminal_line_read``) share ``needs_index``: what the writer needs
``@k`` for, the reader reads back as that terminal's facts.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from ..string_literal import quote_name
from .lvnet_drives import is_dead_slot
from .lvnet_settings import lvnet_settings_group
from .netlist_models import (
    NetlistInstance,
    NetlistInstanceKind,
    TerminalSettings,
    TypeText,
)

_ROW_KINDS = frozenset(
    {NetlistInstanceKind.PROPERTY_NODE, NetlistInstanceKind.INVOKE_NODE}
)


def is_row_kind(kind: NetlistInstanceKind) -> bool:
    """Whether every terminal of the node is a Property / Invoke row, which always
    carries ``@k``."""
    return kind in _ROW_KINDS


def terminal_names(name: str | None, path: tuple[str, ...]) -> tuple[str, ...]:
    """The quoted-name segments of a terminal token: its path, else its name, else
    none."""
    if path:
        return path
    return () if name is None else (name,)


def needs_index(
    *,
    names: tuple[str, ...],
    repeated: bool,
    gap: bool,
    element: bool,
    row: bool,
) -> bool:
    """Whether a terminal's token carries ``@k``: the name is empty or repeats in
    its direction, a gap precedes it, or it is an element or a Property / Invoke
    row."""
    return not names or repeated or gap or element or row


def terminal_token(
    name: str | None, path: tuple[str, ...], index: int, at_index: bool
) -> str:
    """``'name'``, ``@k`` or ``'name'@k``; ``'a'.'b'@k`` for a nested element."""
    names = terminal_names(name, path)
    text = ".".join(quote_name(segment) for segment in names)
    if at_index or not names:
        text += f"@{index}"
    return text


@dataclass(frozen=True)
class PlannedTerminal:
    """One written terminal of a node: where it sits and how its token reads."""

    direction: str  # "in" | "out"
    index: int
    name: str | None
    path: tuple[str, ...]
    at_index: bool
    hidden: bool = False

    @property
    def token(self) -> str:
        return terminal_token(self.name, self.path, self.index, self.at_index)


def plan_terminals(
    instance: NetlistInstance, *, verbose: bool = True
) -> list[PlannedTerminal]:
    """The terminals ``instance`` writes, in index order across both directions: an
    unwired ``Void`` slot (``is_dead_slot``) has no line, and an unwired hidden
    terminal has its line in verbose text only. The index a line follows is the one
    of the previous line written, hidden or not, so a verbose line after a hidden one
    carries ``@k`` only for the reasons any line does."""
    row = is_row_kind(instance.kind)
    # (index, direction, name, path, element, hidden)
    facts: list[tuple[int, str, str | None, tuple[str, ...], bool, bool]] = []
    for b in instance.inputs:
        if is_dead_slot(b.type, b.net is not None):
            continue
        if b.hidden and b.net is None and not verbose:
            continue
        assert b.index is not None
        facts.append((b.index, "in", b.name, b.path, b.element, b.hidden))
    for o in instance.outputs:
        if is_dead_slot(o.type, o.read):
            continue
        if o.hidden and not o.read and not verbose:
            continue
        n = o.net
        assert n.index is not None
        facts.append((n.index, "out", n.name, n.path, n.element, o.hidden))
    facts.sort(key=lambda f: f[0])
    counts = Counter((f[1], terminal_names(f[2], f[3])) for f in facts)
    planned: list[PlannedTerminal] = []
    previous = -1
    for index, direction, name, path, element, hidden in facts:
        names = terminal_names(name, path)
        at_index = needs_index(
            names=names,
            repeated=counts[(direction, names)] > 1,
            gap=index != previous + 1,
            element=element,
            row=row,
        )
        planned.append(PlannedTerminal(direction, index, name, path, at_index, hidden))
        previous = index
    return planned


@dataclass(frozen=True)
class TerminalLine:
    """One node terminal line's parts, ready to write."""

    terminal: PlannedTerminal
    type_text: str
    # ``= <source>`` text after the ``=``, for a wired input.
    source: str | None = None
    # The unwired clause (``unwired`` or ``unwired ; default <value>``), for an
    # unwired input.
    unwired: str | None = None
    # The codes of the Property Node row the terminal is, one per segment of its
    # path, and the row's class type when it differs from the node's reference type.
    property_code: tuple[int, ...] = ()
    class_type: TypeText | None = None


def terminal_line_text(line: TerminalLine) -> str:
    """``in|out <terminal> : <type>[ with (<settings>)][ = <source> | <unwired>]``."""
    text = f"{line.terminal.direction} {line.terminal.token} : {line.type_text}"
    text += lvnet_settings_group(
        TerminalSettings(
            hidden=line.terminal.hidden,
            property_code=line.property_code,
            class_type=line.class_type,
        )
    )
    if line.source is not None:
        text += f" = {line.source}"
    elif line.unwired is not None:
        text += f" {line.unwired}"
    return text
