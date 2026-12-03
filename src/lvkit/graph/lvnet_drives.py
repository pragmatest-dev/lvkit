"""The drive lines of a scope: ``<net> = <source>`` pairs a structure writes.

A structure opens its block with the wires into it that no frame reads, closes
each frame with the values the frame drives onto the structure's output nets,
and a loop writes its count and conditional-terminal wires. Each function takes
``render_source``, the one function that spells a source
(``render_lvnet._render_lvnet_source`` bound to its handle map).
"""

from __future__ import annotations

from typing import Protocol

from ..models import LVType
from .lvnet_grammar import (
    _LVNET_DRIVER_OP,
    _LVNET_LOOP_CONDITION_TERMINAL,
    _LVNET_LOOP_COUNT_TERMINAL,
    _LVNET_SEQUENCE_LOCAL_UNREADABLE,
    _LVNET_TERMINAL_SEP,
    _LVNET_UNWIRED,
    _LVNET_UNWIRED_KEYWORD,
    _TUNNEL_INPUT_NAME_RE,
    _TUNNEL_OUTPUT_NAME_RE,
)
from .lvnet_scalar import lvnet_literal_token
from .lvnet_type_write import type_text
from .netlist_models import (
    ConstantRef,
    DefaultValue,
    ForLoopSettings,
    FrameOutputDrive,
    GammaMerge,
    NetlistScope,
    NetRef,
    SequenceLocalDrive,
    SequenceLocalUnreadable,
    TunnelType,
    WhileLoopSettings,
)
from .netref_text import terminal_word_of
from .structure_terminal_types import CASE_SELECTOR_TERMINAL, fixed_terminal_type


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


def lvnet_loop_net(scope: NetlistScope, terminal: str) -> str:
    """A loop's own terminal as a net name: ``loop_<uid>::<terminal>``."""
    return f"loop_{scope.uid}{_LVNET_TERMINAL_SEP}{terminal}"


def loop_count_drives(
    scope: NetlistScope, render_source: SourceText
) -> list[tuple[str, str]]:
    """The ``(net, source)`` line for a For Loop's count wire
    (``loop_<uid>::N = <source>``); none when nothing is wired to it."""
    if scope.count is None:
        return []
    return [
        (
            lvnet_loop_net(scope, _LVNET_LOOP_COUNT_TERMINAL),
            render_source(scope.count, fixed_terminal_type(_LVNET_LOOP_COUNT_TERMINAL)),
        )
    ]


def loop_condition_drives(
    scope: NetlistScope, render_source: SourceText
) -> list[tuple[str, str]]:
    """The ``(net, source)`` line for the wire on a loop's conditional terminal
    (``loop_<uid>::condition = <source>``, ``?`` when it is unwired); none for a
    loop with no conditional terminal."""
    if not isinstance(scope.settings, ForLoopSettings | WhileLoopSettings):
        return []
    if scope.settings.stop is None:
        return []
    source = (
        render_source(
            scope.selector, fixed_terminal_type(_LVNET_LOOP_CONDITION_TERMINAL)
        )
        if scope.selector is not None
        else _LVNET_UNWIRED
    )
    return [(lvnet_loop_net(scope, _LVNET_LOOP_CONDITION_TERMINAL), source)]


def structure_input_drives(
    scope: NetlistScope, render_source: SourceText
) -> list[tuple[str, str]]:
    """The ``(net, source)`` lines a structure opens its block with: each wire
    into it that no frame reads (``sequence_<uid>::in0 = <source>``), an Event
    Structure's ``timeout`` and the wire into the left terminal of its
    ``dynamic`` pair."""
    return [
        (
            render_source(i.net),
            render_source(
                i.value,
                fixed_terminal_type(terminal_word_of(i.net)) or i.tunnel_type.lv_type,
            ),
        )
        for i in scope.inputs
    ]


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
                        else render_source(entry.source, merge.tunnel_type.lv_type),
                    )
                )
        elif isinstance(merge, SequenceLocalDrive | FrameOutputDrive):
            if merge.position == position:
                site = (
                    merge.tunnel_type.lv_type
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


def structure_tunnel_declarations(
    scope: NetlistScope,
) -> list[tuple[str, str, TunnelType]]:
    """The ``(direction, name, type)`` of each tunnel a structure declares under its
    header (lvnet §8): a case's selector when a constant is wired to it, its output
    tunnels, then the input tunnels no frame reads.
    A loop's output tunnels and shift registers state their type on their own
    line instead."""
    declared: dict[tuple[str, str], TunnelType] = {}
    selector = scope.selector
    if (
        scope.kind == "case"
        and isinstance(selector, ConstantRef)
        and selector.lv_type is not None
    ):
        declared[("in", CASE_SELECTOR_TERMINAL)] = TunnelType(
            type_text(selector.lv_type), selector.lv_type
        )
    if scope.kind not in ("for", "while"):
        for out in scope.outputs:
            if not isinstance(out, GammaMerge | FrameOutputDrive):
                continue
            name = terminal_word_of(out.net)
            if _TUNNEL_OUTPUT_NAME_RE.match(name):
                declared.setdefault(("out", name), out.tunnel_type)
    for entry in scope.inputs:
        name = terminal_word_of(entry.net)
        if _TUNNEL_INPUT_NAME_RE.match(name):
            declared.setdefault(("in", name), entry.tunnel_type)
    return [(d, n, tt) for (d, n), tt in declared.items()]
