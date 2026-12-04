"""Reading Terminal lines (spec §3, §8): a node's terminal token and each line's
index and element flag, and a structure's bare terminal id. The inverse of
``lvnet_terminal_line``."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from .lvnet_lex import read_name
from .lvnet_quoted import LvnetParseError
from .lvnet_terminal_line import needs_index, terminal_names

_NAME_QUOTE = "'"
_PATH_SEP = "."
_INDEX_MARK = "@"


@dataclass(frozen=True)
class TerminalToken:
    """A terminal token as written: the last name, the path when it has more than
    one level, and the ``@k`` when written."""

    name: str | None
    path: tuple[str, ...]
    index: int | None


def read_terminal_token(text: str, start: int = 0) -> tuple[TerminalToken, int]:
    """``(the token, the index after it)`` of the terminal token at
    ``text[start]``: ``'a'``, ``'a'.'b'``, ``@k`` or either with ``@k``."""
    names: list[str] = []
    i = start
    if text[i : i + 1] == _NAME_QUOTE:
        while True:
            name, i = read_name(text, i)
            names.append(name)
            if text[i : i + 1] == _PATH_SEP and text[i + 1 : i + 2] == _NAME_QUOTE:
                i += 1
                continue
            break
    index: int | None = None
    if text[i : i + 1] == _INDEX_MARK:
        j = i + 1
        if text[j : j + 1] == "-":
            j += 1
        digits = j
        while j < len(text) and text[j] in "0123456789":
            j += 1
        if j == digits:
            raise LvnetParseError(f"'@' with no index in a terminal: {text[start:]!r}")
        index = int(text[i + 1 : j])
        i = j
    if not names and index is None:
        raise LvnetParseError(f"expected a terminal token at {text[start:]!r}")
    return (
        TerminalToken(
            name=names[-1] if names else None,
            path=tuple(names) if len(names) > 1 else (),
            index=index,
        ),
        i,
    )


def read_structure_terminal_id(text: str) -> tuple[str, int]:
    """``(the terminal id, the index after it)`` of the structure terminal id at
    the start of ``text``: the bare id (``in0``, ``selector``, ``shift0-back2``) up
    to the space before `` : ``."""
    end = text.find(" ")
    if end == -1:
        end = len(text)
    if end == 0:
        raise LvnetParseError(f"expected a structure terminal id at {text!r}")
    return text[:end], end


@dataclass(frozen=True)
class WrittenTerminal:
    """What the reader recovers for one terminal line: its index on the node and
    whether it is a Bundle / Unbundle By Name element."""

    index: int
    element: bool


def written_terminals(
    lines: Sequence[tuple[str, TerminalToken, bool]], *, row: bool
) -> list[WrittenTerminal]:
    """Each line's index and element flag, from its ``(direction, token, hidden)``
    in text order: the inverse of ``plan_terminals``. A line without ``@k`` has the
    index of the previous line written plus one; an ``@k`` that no empty name,
    repeat or gap explains is an element's, unless the node's terminals are all rows."""
    counts = Counter(
        (direction, terminal_names(t.name, t.path)) for direction, t, _ in lines
    )
    result: list[WrittenTerminal] = []
    previous = -1
    for direction, token, _ in lines:
        index = previous + 1 if token.index is None else token.index
        explained = needs_index(
            names=terminal_names(token.name, token.path),
            repeated=counts[(direction, terminal_names(token.name, token.path))] > 1,
            gap=index != previous + 1,
            element=False,
            row=False,
        )
        result.append(
            WrittenTerminal(
                index, element=token.index is not None and not explained and not row
            )
        )
        previous = index
    return result
