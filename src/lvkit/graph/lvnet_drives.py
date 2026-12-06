"""The drive lines of a scope: ``<net> = <source>`` pairs a structure writes.

A structure closes each frame with the values the frame drives onto the structure's
output nets. Each function takes ``render_source``, the one function that spells a
source (``render_lvnet._render_lvnet_source`` bound to its handle map).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from ..models import LVType
from .lvnet_grammar import (
    _LVNET_DRIVER_OP,
    _LVNET_SEQUENCE_LOCAL_UNREADABLE,
    _LVNET_UNWIRED_KEYWORD,
)
from .lvnet_scalar import lvnet_literal_token
from .netlist_models import (
    DefaultValue,
    FrameOutputDrive,
    GammaMerge,
    NetlistScope,
    NetRef,
    ScopeTerminal,
    SequenceLocalDrive,
    SequenceLocalUnreadable,
    StructureTerminal,
)


class SourceText(Protocol):
    """How a source is spelled; ``site_type`` is the type the position that reads it
    declares, so a constant of another type can say its own."""

    def __call__(
        self, source: NetRef | DefaultValue, site_type: LVType | None = None
    ) -> str: ...


def drive_line(net: str, source: str) -> str:
    """One drive line: ``<net> = <source>``, or ``<net> unwired`` for a tunnel a
    frame leaves unwired (its source is the word ``unwired``)."""
    if source == _LVNET_UNWIRED_KEYWORD:
        return f"{net} {_LVNET_UNWIRED_KEYWORD}"
    return f"{net}{_LVNET_DRIVER_OP}{source}"


def is_dead_slot(type_descriptor: str, wired: bool) -> bool:
    """Whether a ``Void`` terminal is a dead connector-pane slot, which lvnet does
    not show. A ``Void`` terminal with a wire is real -- its type is simply not
    recorded -- and keeps its line."""
    return type_descriptor == "Void" and not wired


def terminal_type(
    terminals: Sequence[ScopeTerminal], net: StructureTerminal
) -> LVType | None:
    """The type ``terminals`` (a structure's) declare for the terminal ``net`` names
    (``None`` when they declare none)."""
    return next((t.declared.lv_type for t in terminals if t.net == net), None)


def frame_drives(
    scope: NetlistScope, position: int, render_source: SourceText
) -> list[tuple[str, str]]:
    """The ``(net, source)`` drive lines closing the frame at ``position`` of
    ``scope.frames``: the value it puts on each case / event output tunnel (an
    unwired frame takes the word ``unwired``), then each sequence local it
    writes, each output tunnel a Sequence or Disable structure's frame wires,
    and the dynamic-pair value an Event frame wires. Drives are matched to the
    frame by position, so two frames with one label keep their own lines."""
    lines: list[tuple[str, str]] = []
    for merge in scope.outputs:
        if isinstance(merge, GammaMerge):
            entry = next((c for c in merge.cases if c.position == position), None)
            if entry is not None:
                lines.append(
                    (
                        render_source(merge.net),
                        _LVNET_UNWIRED_KEYWORD
                        if isinstance(entry.source, DefaultValue)
                        else render_source(
                            entry.source, terminal_type(scope.terminals, merge.net)
                        ),
                    )
                )
        elif isinstance(merge, SequenceLocalDrive | FrameOutputDrive):
            if merge.position == position:
                site = (
                    terminal_type(scope.terminals, merge.net)
                    if isinstance(merge, FrameOutputDrive)
                    else None
                )
                lines.append(
                    (render_source(merge.net), render_source(merge.value, site))
                )
        elif isinstance(merge, SequenceLocalUnreadable) and merge.position == position:
            attribute = (
                f"({_LVNET_SEQUENCE_LOCAL_UNREADABLE} "
                f"{lvnet_literal_token(merge.reason)})"
            )
            lines.append((render_source(merge.net), attribute))
    return lines
