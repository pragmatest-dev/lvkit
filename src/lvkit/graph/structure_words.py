"""The keyword of each kind of structure (spec §8), which is also the word of its
handle: ``case-structure#487``, ``while-loop#11697``.

A leaf module: the writer, the reader and the net references all take the words
from here.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from ..models import DisableStructureKind

CASE_WORD = "case-structure"
FOR_LOOP_WORD = "for-loop"
WHILE_LOOP_WORD = "while-loop"
FLAT_SEQUENCE_WORD = "flat-sequence"
STACKED_SEQUENCE_WORD = "stacked-sequence"
EVENT_WORD = "event-structure"
IN_PLACE_WORD = "in-place-element"

DISABLE_WORDS: dict[DisableStructureKind, str] = {
    DisableStructureKind.DIAGRAM: "diagram-disable",
    DisableStructureKind.CONDITIONAL: "conditional-disable",
    DisableStructureKind.TYPE_SPEC: "type-specialization",
}

LOOP_WORDS = frozenset({FOR_LOOP_WORD, WHILE_LOOP_WORD})
SEQUENCE_WORDS = frozenset({FLAT_SEQUENCE_WORD, STACKED_SEQUENCE_WORD})
STRUCTURE_WORDS = frozenset(
    {
        CASE_WORD,
        *LOOP_WORDS,
        *SEQUENCE_WORDS,
        EVENT_WORD,
        IN_PLACE_WORD,
        *DISABLE_WORDS.values(),
    }
)

# Matches the word of any structure handle (longest first, so no word is taken
# for the start of another).
STRUCTURE_WORDS_PATTERN = "|".join(
    re.escape(word) for word in sorted(STRUCTURE_WORDS, key=lambda w: (-len(w), w))
)

# The word of a NetlistScope kind that has one word per kind.
_WORD_OF_KIND = {
    "case": CASE_WORD,
    "for": FOR_LOOP_WORD,
    "while": WHILE_LOOP_WORD,
    "event": EVENT_WORD,
    "inplace": IN_PLACE_WORD,
}


def structure_word(
    kind: str,
    *,
    sequence_is_flat: bool = True,
    disable_kind: DisableStructureKind = DisableStructureKind.DIAGRAM,
) -> str:
    """The keyword of a structure of ``NetlistScope.kind`` ``kind``: its header
    word and the word of its handle."""
    if kind == "sequence":
        return FLAT_SEQUENCE_WORD if sequence_is_flat else STACKED_SEQUENCE_WORD
    if kind == "disabled":
        return DISABLE_WORDS[disable_kind]
    return _WORD_OF_KIND[kind]


def structure_handle(word: str, uid: str) -> str:
    """``<word>#<uid>``: a structure's handle."""
    return f"{word}#{uid}"


class WordParts(NamedTuple):
    """What a structure word says: the ``NetlistScope.kind``, whether a sequence is
    flat and which Disable structure it is."""

    kind: str
    sequence_is_flat: bool
    disable_kind: DisableStructureKind


def _parts_by_word() -> dict[str, WordParts]:
    parts = {
        structure_word(kind): WordParts(kind, True, DisableStructureKind.DIAGRAM)
        for kind in _WORD_OF_KIND
    }
    for flat in (True, False):
        parts[structure_word("sequence", sequence_is_flat=flat)] = WordParts(
            "sequence", flat, DisableStructureKind.DIAGRAM
        )
    for disable_kind in DisableStructureKind:
        parts[structure_word("disabled", disable_kind=disable_kind)] = WordParts(
            "disabled", True, disable_kind
        )
    return parts


_PARTS_BY_WORD = _parts_by_word()


def structure_word_parts(word: str) -> WordParts:
    """The inverse of ``structure_word``; ``KeyError`` for a word that is no
    structure's."""
    return _PARTS_BY_WORD[word]
