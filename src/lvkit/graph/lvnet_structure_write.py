"""Writing a structure's Terminal lines (spec §8): the terminals a structure declares
on lines of its own block, each with its type, settings and the wire into it.

``in selector : Error = front-panel::'error in (no error)'``,
``tunnel in0 : I32 with (mode=indexing) = <source>``, ``tunnel out0 : I32``,
``shift-register shift0 : Error with (depth=2) = <source>``,
``in N : I32 with (hidden=True)``,
``out i : I32``, ``sequence-local local0 : I32 with (frame=1)``, ``out get0 : I32``,
``in put0 : I32``. Each function takes the one function that spells a source
(``render_lvnet._render_lvnet_source`` bound to its handle map) and the one that
spells an unwired terminal.
"""

from __future__ import annotations

from collections.abc import Callable

from ..models import TunnelMode
from .border_kind import BorderKind, terminal_word
from .lvnet_drives import SourceText, drive_line
from .lvnet_grammar import _LVNET_DRIVER_OP, _LVNET_TERMINAL_SEP, _LVNET_TYPE_SEP
from .lvnet_settings import lvnet_settings_group
from .lvnet_type_write import Expansion, type_text
from .netlist_models import (
    NET_REF_CLASSES,
    DefaultValue,
    NetlistScope,
    NetRef,
    ScopeTerminal,
    StructureTerminalSettings,
    TunnelModeSetting,
)

UnwiredText = Callable[[DefaultValue], str]

# The kinds written ``tunnel <id>``: the id says the direction (``in0``, ``out0``).
TUNNEL_KINDS = frozenset(
    {
        BorderKind.STRUCTURE_INPUT,
        BorderKind.CASE_OUTPUT,
        BorderKind.LOOP_OUTPUT,
        BorderKind.FRAME_OUTPUT,
        BorderKind.IN_PLACE_OUTPUT,
    }
)
SHIFT_REGISTER_WORD = "shift-register"
SEQUENCE_LOCAL_WORD = "sequence-local"
TUNNEL_WORD = "tunnel"

_MODE_SETTING = {
    TunnelMode.INDEXING: TunnelModeSetting.INDEXING,
    TunnelMode.CONCATENATING: TunnelModeSetting.CONCATENATING,
}


def terminal_settings(terminal: ScopeTerminal) -> StructureTerminalSettings:
    """The settings a terminal's line writes; indexing disabled (a plain tunnel, Last
    Value) and a shift register's depth of 1 are not written."""
    return StructureTerminalSettings(
        hidden=terminal.hidden,
        mode=_MODE_SETTING.get(terminal.mode) if terminal.mode is not None else None,
        conditional=terminal.conditional,
        depth=terminal.depth
        if terminal.net.kind is BorderKind.SHIFT_REGISTER and terminal.depth != 1
        else None,
        frame=terminal.frame,
    )


def terminal_id(terminal: ScopeTerminal) -> str:
    """The terminal's id after its structure's handle: ``selector``, ``in0``,
    ``shift1``."""
    return terminal_word(terminal.net.kind, terminal.net.ordinal)


def terminal_head(terminal: ScopeTerminal) -> str:
    """The words a terminal's line opens with: ``in selector``, ``out i``,
    ``tunnel in0``, ``shift-register shift0``."""
    word = terminal_id(terminal)
    kind = terminal.net.kind
    if kind is BorderKind.SHIFT_REGISTER:
        return f"{SHIFT_REGISTER_WORD} {word}"
    if kind is BorderKind.SEQUENCE_LOCAL:
        return f"{SEQUENCE_LOCAL_WORD} {word}"
    if kind in TUNNEL_KINDS:
        return f"{TUNNEL_WORD} {word}"
    return f"{terminal.direction} {word}"


def sink_text(handle: str, word: str) -> str:
    """``<handle>::<word>``: the sink of a wire line into a structure terminal."""
    return f"{handle}{_LVNET_TERMINAL_SEP}{word}"


def _source_clause(
    source: NetRef | DefaultValue,
    declared: object,
    render_source: SourceText,
    unwired_text: UnwiredText,
) -> str:
    if isinstance(source, DefaultValue):
        return f" {unwired_text(source)}"
    return f"{_LVNET_DRIVER_OP}{render_source(source, declared)}"  # type: ignore[arg-type]


def terminal_line(
    terminal: ScopeTerminal,
    render_source: SourceText,
    unwired_text: UnwiredText,
    expansion: Expansion | None = None,
) -> str:
    """One Terminal line: ``<head> : <type>[ with (<settings>)]
    [ = <source> | unwired]``; ``expansion`` says which named types in the type are
    written by their structure."""
    shown = type_text(terminal.declared.lv_type, expansion)
    line = (
        f"{terminal_head(terminal)}{_LVNET_TYPE_SEP}{shown}"
        f"{lvnet_settings_group(terminal_settings(terminal))}"
    )
    if terminal.source is not None:
        line += _source_clause(
            terminal.source, terminal.declared.lv_type, render_source, unwired_text
        )
    return line


def init_back_lines(
    terminal: ScopeTerminal,
    handle: str,
    render_source: SourceText,
    unwired_text: UnwiredText,
) -> list[str]:
    """A stacked shift register's extra left elements, wired right after its line:
    ``<handle>::shift<k>-init-back<j> = <source> | unwired``."""
    lines: list[str] = []
    for j, source in enumerate(terminal.back, start=1):
        sink = sink_text(handle, f"{terminal_id(terminal)}-init-back{j}")
        if isinstance(source, DefaultValue):
            lines.append(f"{sink} {unwired_text(source)}")
        else:
            lines.append(
                drive_line(sink, render_source(source, terminal.declared.lv_type))
            )
    return lines


def scope_terminal_lines(
    scope: NetlistScope,
    handle: str,
    render_source: SourceText,
    unwired_text: UnwiredText,
    expansion: Expansion | None = None,
    *,
    verbose: bool,
) -> list[str]:
    """Every Terminal line of ``scope`` in the order of ``scope.terminals``, each
    stacked shift register followed by its ``init-back`` wires. Terse text leaves
    out a hidden terminal that nothing is wired to (§3)."""
    lines: list[str] = []
    for terminal in scope.terminals:
        if (
            terminal.hidden
            and not verbose
            and not isinstance(terminal.source, NET_REF_CLASSES)
        ):
            continue
        lines.append(terminal_line(terminal, render_source, unwired_text, expansion))
        lines.extend(init_back_lines(terminal, handle, render_source, unwired_text))
    return lines
