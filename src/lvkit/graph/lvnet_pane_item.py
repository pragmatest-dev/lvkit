"""One connector-pane item (spec §3, §5, §7a): ``in|out '<label>'[#<uid>][@<k>] :
<type> [<requirement>]``, and what it is made of.

A front-panel terminal's line, a ``uses:`` entry's connector-pane line and an item
of a ``ConnectorPane{…}`` type (§10.2) all start with this, so the words are
written and read once here: the direction word, the ``'<label>'#<uid>@<k>`` token
(an unlabelled item is ``@<k>``), the requirement word and the ``follows`` part.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from ..string_literal import quote_name
from .interface_order import WiringRequirement
from .lvnet_grammar import _LVNET_TYPE_SEP, _LVNET_UNWIRED
from .lvnet_lex import read_name, scan_uid
from .lvnet_positions import positions_text, read_positions
from .lvnet_quoted import LvnetParseError

NAME_QUOTE = "'"
UID_MARK = "#"
INDEX_MARK = "@"
DIRECTIONS = {"in": "input", "out": "output"}
DYNAMIC_DISPATCH_WORD = "dynamic-dispatch"
FOLLOWS_KEY = "follows"

REQUIREMENT_WORDS = {
    WiringRequirement.REQUIRED: "required",
    WiringRequirement.OPTIONAL: "optional",
    WiringRequirement.DYNAMIC_DISPATCH: DYNAMIC_DISPATCH_WORD,
    WiringRequirement.UNKNOWN: _LVNET_UNWIRED,
}
REQUIREMENT_BY_WORD = {word: req for req, word in REQUIREMENT_WORDS.items()}

_FOLLOWS_PART = re.compile(rf"with \({FOLLOWS_KEY}=(\[.*\])\)")


def front_panel_token(name: str, uid: str | None, index: int | None) -> str:
    """``'<label>'``, with ``#<uid>`` and ``@<k>`` after it when given."""
    text = quote_name(name)
    if uid is not None:
        text += f"{UID_MARK}{uid}"
    if index is not None:
        text += f"{INDEX_MARK}{index}"
    return text


def item_text(
    direction: str, token: str, type_str: str, requirement: str | None = None
) -> str:
    """``in|out <token> : <type>[ <requirement>]``; ``direction`` is ``input`` or
    ``output``."""
    word = "in" if direction == "input" else "out"
    text = f"{word} {token}{_LVNET_TYPE_SEP}{type_str}"
    return text if requirement is None else f"{text} {requirement}"


def follows_text(follows: tuple[int, ...]) -> str:
    """`` with (follows=[@11, @12])``: the slots an item's type follows; nothing
    for none."""
    if not follows:
        return ""
    return f" with ({FOLLOWS_KEY}={positions_text(follows)})"


def read_follows(text: str) -> tuple[int, ...]:
    """The slots of a `` with (follows=[@11, @12])`` part, ``()`` for no text; any
    other text is a grammar violation."""
    if not text.strip():
        return ()
    found = _FOLLOWS_PART.fullmatch(text.strip())
    if found is None:
        raise LvnetParseError(f"not a 'with (follows=[@k, …])' part: {text!r}")
    return read_positions(found.group(1))


def read_token(
    text: str, *, labelled: bool = True
) -> tuple[str | None, str | None, int | None, int]:
    """``(label, uid, index, the index after it)`` of the token at the start of
    ``text``; with ``labelled=False`` the label may be missing (``@<k>`` alone)."""
    name: str | None = None
    i = 0
    if text[:1] == NAME_QUOTE:
        name, i = read_name(text)
    elif labelled or text[:1] != INDEX_MARK:
        raise LvnetParseError(f"expected a quoted label at {text!r}")
    uid: str | None = None
    if text[i : i + 1] == UID_MARK:
        end = scan_uid(text, i)
        if end is None:
            raise LvnetParseError(f"a label's #<uid> is digits: {text!r}")
        uid = text[i + 1 : end]
        i = end
    index: int | None = None
    if text[i : i + 1] == INDEX_MARK:
        j = i + 1
        while j < len(text) and text[j].isdigit():
            j += 1
        if j == i + 1:
            raise LvnetParseError(f"'@' with no index in a terminal: {text!r}")
        index = int(text[i + 1 : j])
        i = j
    return name, uid, index, i


@dataclass(frozen=True)
class PaneItem:
    """What one item of a ``ConnectorPane{…}`` type says: ``requirement`` is the
    word written (``required``, ``optional``, ``dynamic-dispatch``), None for
    recommended."""

    direction: str  # "input" | "output"
    label: str | None
    index: int
    type: str
    requirement: str | None
    follows: tuple[int, ...]


_PANE_REQUIREMENTS = frozenset(
    {REQUIREMENT_WORDS[WiringRequirement.REQUIRED]}
    | {REQUIREMENT_WORDS[WiringRequirement.OPTIONAL], DYNAMIC_DISPATCH_WORD}
)


def read_pane_item(
    content: str, type_prefix: Callable[[str], tuple[str, str]]
) -> PaneItem:
    """The item ``content`` says; ``type_prefix`` splits the text after `` : ``
    into the type and what follows it."""
    word, _, rest = content.partition(" ")
    direction = DIRECTIONS.get(word)
    if direction is None:
        raise LvnetParseError(
            f"expected an 'in '/'out' connector-pane item: {content!r}"
        )
    label, uid, index, end = read_token(rest, labelled=False)
    if uid is not None or index is None:
        raise LvnetParseError(
            f"a connector-pane item is `'<label>'@<k>` or `@<k>`: {content!r}"
        )
    if not rest[end:].startswith(_LVNET_TYPE_SEP):
        raise LvnetParseError(f"missing ' : <Type>' clause: {content!r}")
    type_str, tail = type_prefix(rest[end + len(_LVNET_TYPE_SEP) :])
    follows_at = tail.find(" with (")
    head = tail if follows_at == -1 else tail[:follows_at]
    follows = "" if follows_at == -1 else tail[follows_at:]
    words = head.split()
    if len(words) > 1 or (words and words[0] not in _PANE_REQUIREMENTS):
        raise LvnetParseError(f"unexpected text after the type: {head.strip()!r}")
    return PaneItem(
        direction,
        label,
        index,
        type_str,
        words[0] if words else None,
        read_follows(follows),
    )
