"""A list of terminal positions (spec §2.3): ``[@0, @2..@4, @7]``.

A position is ``@<k>``; a run of three or more consecutive positions is written
``@<a>..@<b>``. One writer and one reader, shared by ``object=``, ``rows=`` and
``follows=``.
"""

from __future__ import annotations

import re

from .lvnet_lex import split_top_level
from .lvnet_quoted import LvnetParseError

POSITION_MARK = "@"
RANGE_MARK = ".."
_LIST_SEP = ", "
_MIN_RANGE = 3
_POSITION = re.compile(
    rf"{POSITION_MARK}(\d+)(?:{re.escape(RANGE_MARK)}{POSITION_MARK}(\d+))?"
)


def positions_text(positions: tuple[int, ...]) -> str:
    """``[@0, @2..@4]`` for ``positions``, each run of consecutive positions that
    is three or more long as a range."""
    parts: list[str] = []
    i = 0
    while i < len(positions):
        j = i
        while j + 1 < len(positions) and positions[j + 1] == positions[j] + 1:
            j += 1
        if j - i + 1 >= _MIN_RANGE:
            parts.append(
                f"{POSITION_MARK}{positions[i]}{RANGE_MARK}{POSITION_MARK}{positions[j]}"
            )
        else:
            parts.extend(f"{POSITION_MARK}{k}" for k in positions[i : j + 1])
        i = j + 1
    return "[" + _LIST_SEP.join(parts) + "]"


def read_positions(text: str) -> tuple[int, ...]:
    """The positions ``text`` lists; a text that is not a position list is a
    grammar violation."""
    if not (text.startswith("[") and text.endswith("]")):
        raise LvnetParseError(f"not a position list '[@k, …]': {text!r}")
    positions: list[int] = []
    for part in split_top_level(text[1:-1], _LIST_SEP):
        found = _POSITION.fullmatch(part)
        if found is None:
            raise LvnetParseError(f"not a position '@k' or '@a..@b': {part!r}")
        first = int(found.group(1))
        last = first if found.group(2) is None else int(found.group(2))
        if last < first:
            raise LvnetParseError(f"a position range runs upward: {part!r}")
        positions.extend(range(first, last + 1))
    if not positions:
        raise LvnetParseError(f"an empty position list: {text!r}")
    return tuple(positions)
