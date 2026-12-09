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
    NetlistInstanceKind,
    NetlistScope,
    NetRef,
    ScopeTerminal,
    SequenceLocalDrive,
    SequenceLocalUnreadable,
    StructureTerminal,
)
from .op_walk import is_void_slot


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


# The kinds that call a VI: the pattern of the callee's connector pane the call
# records gives every slot, so the call's unwired ``Void`` terminal is not written.
# Nothing else holds another node's, so verbose text writes every one.
_VI_CALL_KINDS = frozenset({NetlistInstanceKind.SUBVI, NetlistInstanceKind.EXPRESS_VI})


# The type of a terminal the file records no type or value for.
VOID_TYPE = "Void"


def is_dead_slot(lv_type: LVType | None, wired: bool) -> bool:
    """Whether a ``Void`` terminal is an unused connector-pane slot. A ``Void``
    terminal with a wire is real -- its type is simply not recorded."""
    return is_void_slot(lv_type) and not wired


def is_unwritten_slot(
    kind: NetlistInstanceKind,
    lv_type: LVType | None,
    wired: bool,
    *,
    verbose: bool,
    pattern: int | None,
    hidden: bool,
) -> bool:
    """Whether lvnet leaves out a node terminal: an unwired ``Void`` terminal
    (``is_dead_slot``) in terse text, and in verbose text one of a VI call that
    records the ``pattern`` of its callee's connector pane, which gives the slot,
    unless the terminal is hidden (its line says so). Verbose text writes every
    other node's, and every one of a call with no pattern."""
    return is_dead_slot(lv_type, wired) and (
        not verbose
        or (kind in _VI_CALL_KINDS and pattern is not None and not hidden)
    )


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
