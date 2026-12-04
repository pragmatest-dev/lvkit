"""A node's handle (spec §9): the one name a node has where it is declared and
wherever a wire reads it.

A node that calls something named, a ``subvi`` or a ``function``, is
``'<name>'#<uid>``: the node's own name, quoted, and its block-diagram uid. The
reference to one of its terminals is ``<handle>::<terminal>``. Every other kind
keeps the ``<base>_<uid>`` handle of ``render_lvnet`` until its name has a
setting to live in.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..string_literal import quote_name
from .lvnet_lex import read_name, scan_name_handle
from .lvnet_quoted import LvnetParseError
from .netlist_models import NetlistInstanceKind

_UID_MARK = "#"
_TERMINAL_SEP = "::"

# The kinds whose handle is ``'<name>'#<uid>``.
_NAME_HANDLE_KINDS = frozenset(
    {NetlistInstanceKind.SUBVI, NetlistInstanceKind.FUNCTION}
)


def has_name_handle(kind: NetlistInstanceKind) -> bool:
    """Whether ``kind``'s handle is ``'<name>'#<uid>``."""
    return kind in _NAME_HANDLE_KINDS


def name_handle_text(name: str, uid: str) -> str:
    """``'<name>'#<uid>``."""
    return f"{quote_name(name)}{_UID_MARK}{uid}"


@dataclass(frozen=True)
class NameHandle:
    """A read ``'<name>'#<uid>``."""

    name: str
    uid: str


def read_name_handle(text: str, start: int = 0) -> tuple[NameHandle, int] | None:
    """``(the handle, the index after it)`` of the ``'<name>'#<uid>`` at
    ``text[start]``, or ``None`` when the text there is not one (it does not open
    with a quote, the quote never closes, or no ``#<digits>`` follows it)."""
    end = scan_name_handle(text, start)
    if end is None:
        return None
    name, name_end = read_name(text, start)
    return NameHandle(name, text[name_end + len(_UID_MARK) : end]), end


def require_name_handle(text: str, where: str) -> NameHandle:
    """The whole of ``text`` as a ``'<name>'#<uid>``; anything else is a grammar
    violation."""
    found = read_name_handle(text)
    if found is None or found[1] != len(text):
        raise LvnetParseError(
            f"{where}: expected a handle written '<name>'#<uid>, got {text!r}"
        )
    return found[0]


def split_reference(text: str) -> tuple[str, str] | None:
    """``(handle, terminal text)`` of ``<handle>::<terminal>``, or ``None`` when
    ``text`` is not a terminal reference. A ``'<name>'#<uid>`` handle ends at its
    uid, so a ``::`` inside its name does not split it."""
    found = read_name_handle(text)
    if found is not None:
        end = found[1]
        if text[end : end + len(_TERMINAL_SEP)] != _TERMINAL_SEP:
            return None
        return text[:end], text[end + len(_TERMINAL_SEP) :]
    handle, sep, terminal = text.partition(_TERMINAL_SEP)
    return (handle, terminal) if sep else None
