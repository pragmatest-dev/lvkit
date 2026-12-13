"""The keyword of each kind of structure (spec §8), which is also the word of its
handle: ``case-structure#487``, ``while-loop#11697``.

A leaf module: the writer, the reader and the net references all take the words
from here.
"""

from __future__ import annotations

import re

from ..models import DisableStructureKind, LoopKind, SequenceKind

CASE_WORD = "case-structure"
FOR_LOOP_WORD = "for-loop"
WHILE_LOOP_WORD = "while-loop"
FLAT_SEQUENCE_WORD = "flat-sequence"
STACKED_SEQUENCE_WORD = "stacked-sequence"
TIMED_LOOP_WORD = "timed-loop"
TIMED_SEQUENCE_WORD = "timed-sequence"
EVENT_WORD = "event-structure"
IN_PLACE_WORD = "in-place-element"

DISABLE_WORDS: dict[DisableStructureKind, str] = {
    DisableStructureKind.DIAGRAM: "diagram-disable",
    DisableStructureKind.CONDITIONAL: "conditional-disable",
    DisableStructureKind.TYPE_SPEC: "type-specialization",
}

SEQUENCE_WORD_OF_KIND: dict[SequenceKind, str] = {
    SequenceKind.FLAT: FLAT_SEQUENCE_WORD,
    SequenceKind.STACKED: STACKED_SEQUENCE_WORD,
    SequenceKind.TIMED: TIMED_SEQUENCE_WORD,
}

LOOP_WORDS = frozenset({FOR_LOOP_WORD, WHILE_LOOP_WORD, TIMED_LOOP_WORD})
SEQUENCE_WORDS = frozenset(SEQUENCE_WORD_OF_KIND.values())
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
    "timed": TIMED_LOOP_WORD,
    "event": EVENT_WORD,
    "inplace": IN_PLACE_WORD,
}


def structure_word(
    kind: str,
    *,
    sequence_kind: SequenceKind = SequenceKind.FLAT,
    disable_kind: DisableStructureKind = DisableStructureKind.DIAGRAM,
) -> str:
    """The keyword of a structure of ``NetlistScope.kind`` ``kind``: its header
    word and the word of its handle."""
    if kind == "sequence":
        return SEQUENCE_WORD_OF_KIND[sequence_kind]
    if kind == "disabled":
        return DISABLE_WORDS[disable_kind]
    return _WORD_OF_KIND[kind]


def structure_handle(word: str, uid: str) -> str:
    """``<word>#<uid>``: a structure's handle."""
    return f"{word}#{uid}"


SEQUENCE_KIND_OF_WORD = {word: kind for kind, word in SEQUENCE_WORD_OF_KIND.items()}

# The ``NetlistScope.kind`` of each kind of loop, and the loop word of each of those
# kinds (from the one table of words above).
LOOP_SCOPE_KIND = {
    LoopKind.FOR: "for",
    LoopKind.WHILE: "while",
    LoopKind.TIMED: "timed",
}
LOOP_SCOPE_KIND_OF_WORD = {
    _WORD_OF_KIND[kind]: kind for kind in LOOP_SCOPE_KIND.values()
}
