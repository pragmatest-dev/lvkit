"""A node's Terminal lines (spec §3): ``in|out <terminal> : <type> [= <source> |
unwired]``, one terminal per line, in index order across both directions, and a
structure's, whose ``<terminal>`` is its bare terminal id (``in0``, ``selector``,
§8).

``<terminal>`` is ``'<name>'``, ``@k`` or ``'<name>'@k``; a Bundle / Unbundle By
Name element inside a nested cluster is named by its path, ``'Support'.'Action'@4``.
``@k``, the terminal's index on its node, is written on every line in verbose text;
in terse text only when the name is empty or repeats among the node's terminals in
its direction. A terminal read from terse text without ``@k`` has no index, and the
node keeps its terminals in the order the lines were written.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from ..string_literal import quote_name
from .lvnet_drives import is_unwritten_slot
from .lvnet_settings import lvnet_settings_group
from .netlist_models import (
    NameText,
    NetlistInstance,
    NetlistOutput,
    NetlistTerminalBinding,
    TerminalSettings,
    TypeText,
)


def terminal_names(name: str | None, path: tuple[str, ...]) -> tuple[str, ...]:
    """The quoted-name segments of a terminal token: its path, else its name, else
    none."""
    if path:
        return path
    return () if name is None else (name,)


def terminal_token(
    name: str | None, path: tuple[str, ...], index: int | None, at_index: bool
) -> str:
    """``'name'``, ``@k`` or ``'name'@k``; ``'a'.'b'@k`` for a nested element."""
    names = terminal_names(name, path)
    text = ".".join(quote_name(segment) for segment in names)
    if (at_index and index is not None) or not names:
        assert index is not None, "a terminal with neither a name nor an index"
        text += f"@{index}"
    return text


@dataclass(frozen=True)
class PlannedTerminal:
    """One written terminal of a node: where it sits and how its token reads."""

    direction: str  # "in" | "out"
    index: int | None
    name: str | None
    path: tuple[str, ...]
    at_index: bool
    hidden: bool = False
    line_order: int | None = None
    # The input binding or the output port the line declares.
    binding: NetlistTerminalBinding | None = None
    output: NetlistOutput | None = None

    @property
    def token(self) -> str:
        return terminal_token(self.name, self.path, self.index, self.at_index)


@dataclass(frozen=True)
class _Fact:
    index: int | None
    direction: str
    name: str | None
    path: tuple[str, ...]
    hidden: bool
    line_order: int | None = None
    binding: NetlistTerminalBinding | None = None
    output: NetlistOutput | None = None


def plan_terminals(
    instance: NetlistInstance, *, verbose: bool = True
) -> list[PlannedTerminal]:
    """The terminals ``instance`` writes: an unwired ``Void`` terminal of a VI call
    that records its pattern (``is_unwritten_slot``) has no line, and an unwired
    hidden terminal has its line in verbose text only.
    In index order across both directions when every terminal has an index, else in
    the order the lines were read in (``line_order``). Verbose text writes ``@k``
    on every line; terse text only where the name is empty or repeats in its
    direction."""
    facts: list[_Fact] = []
    for b in instance.inputs:
        if is_unwritten_slot(
            instance.kind,
            b.lv_type,
            b.net is not None,
            verbose=verbose,
            pattern=instance.pattern,
            hidden=b.hidden,
        ):
            continue
        if b.hidden and b.net is None and not verbose:
            continue
        facts.append(
            _Fact(b.index, "in", b.name, b.path, b.hidden, b.line_order, binding=b)
        )
    for o in instance.outputs:
        if is_unwritten_slot(
            instance.kind,
            o.lv_type,
            o.read,
            verbose=verbose,
            pattern=instance.pattern,
            hidden=o.hidden,
        ):
            continue
        if o.hidden and not o.read and not verbose:
            continue
        n = o.net
        facts.append(
            _Fact(n.index, "out", n.name, n.path, o.hidden, o.line_order, output=o)
        )
    if all(f.index is not None for f in facts):
        facts.sort(key=lambda f: f.index or 0)
    elif all(f.line_order is not None for f in facts):
        facts.sort(key=lambda f: f.line_order or 0)
    counts = Counter((f.direction, terminal_names(f.name, f.path)) for f in facts)
    return [
        PlannedTerminal(
            f.direction,
            f.index,
            f.name,
            f.path,
            at_index=verbose
            or not terminal_names(f.name, f.path)
            or counts[(f.direction, terminal_names(f.name, f.path))] > 1,
            hidden=f.hidden,
            line_order=f.line_order,
            binding=f.binding,
            output=f.output,
        )
        for f in facts
    ]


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
    # The .NET type of a .NET node's terminal that is not a .NET reference.
    dotnet_type: NameText | None = None


def terminal_line_text(line: TerminalLine) -> str:
    """``in|out <terminal> : <type>[ with (<settings>)][ = <source> | <unwired>]``."""
    text = f"{line.terminal.direction} {line.terminal.token} : {line.type_text}"
    text += lvnet_settings_group(
        TerminalSettings(
            hidden=line.terminal.hidden,
            property_code=line.property_code,
            class_type=line.class_type,
            dotnet_type=line.dotnet_type,
        )
    )
    if line.source is not None:
        text += f" = {line.source}"
    elif line.unwired is not None:
        text += f" {line.unwired}"
    return text
