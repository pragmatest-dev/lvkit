"""Reading Terminal lines (spec §3, §8): a node's terminal token and its ``@k``,
and a structure's bare terminal id. The inverse of
``lvnet_terminal_line``."""

from __future__ import annotations

from dataclasses import dataclass

from .lvnet_lex import read_name
from .lvnet_quoted import LvnetParseError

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
