"""Which border of a structure a net is, and the word lvnet writes for it.

A structure's border supplies values to the diagram: an output tunnel, a shift
register, a loop's iteration terminal, a Stacked Sequence local, the borders of an
In Place Element structure, an Event Structure's dynamic terminal and timeout, a
wire into the structure itself.
``StructureTerminal`` (``netlist_models``) names the structure, the kind of border
and its ordinal; this module holds the kinds and how each is written, once.
"""

from __future__ import annotations

import re
from enum import Enum


class BorderKind(Enum):
    """One member per kind of structure-border value a net can be."""

    CASE_OUTPUT = "case output tunnel"
    LOOP_OUTPUT = "loop output tunnel"
    SHIFT_REGISTER = "shift register"
    ITERATION = "iteration terminal"
    FRAME_OUTPUT = "frame output tunnel"
    EVENT_DYNAMIC = "Event Structure dynamic terminal"
    EVENT_TIMEOUT = "Event Structure timeout terminal"
    SEQUENCE_LOCAL = "sequence local"
    IN_PLACE_OUTPUT = "In Place Element output"
    IN_PLACE_GET = "In Place Element border read"
    IN_PLACE_PUT = "In Place Element border input"
    STRUCTURE_INPUT = "structure input tunnel"


# The word after the structure's own (``out`` in ``case_7::out0``) and whether a
# number follows it.
_TERMINAL_STEM: dict[BorderKind, tuple[str, bool]] = {
    BorderKind.CASE_OUTPUT: ("out", True),
    BorderKind.LOOP_OUTPUT: ("out", True),
    BorderKind.FRAME_OUTPUT: ("out", True),
    BorderKind.IN_PLACE_OUTPUT: ("out", True),
    BorderKind.SHIFT_REGISTER: ("shift", True),
    BorderKind.ITERATION: ("i", False),
    BorderKind.EVENT_DYNAMIC: ("dynamic", False),
    BorderKind.EVENT_TIMEOUT: ("timeout", False),
    BorderKind.SEQUENCE_LOCAL: ("local", True),
    BorderKind.IN_PLACE_GET: ("get", True),
    BorderKind.IN_PLACE_PUT: ("put", True),
    BorderKind.STRUCTURE_INPUT: ("in", True),
}

# Which ``out<k>`` kind each structure word's output tunnels are; a Sequence,
# Disable or Event structure's are frame outputs.
_OUTPUT_KIND_OF_WORD: dict[str, BorderKind] = {
    "case": BorderKind.CASE_OUTPUT,
    "loop": BorderKind.LOOP_OUTPUT,
    "inplace": BorderKind.IN_PLACE_OUTPUT,
}

_WORD_RE = re.compile(r"^([a-z]+?)(\d*)$")


def terminal_word(kind: BorderKind, ordinal: int | None) -> str:
    """The border's name after the structure's: ``out0``, ``shift1``, ``i``,
    ``dynamic``."""
    stem, numbered = _TERMINAL_STEM[kind]
    if numbered != (ordinal is not None):
        raise ValueError(
            f"a {kind.value} {'has' if numbered else 'has no'} ordinal, got {ordinal!r}"
        )
    return f"{stem}{ordinal}" if numbered else stem


def parse_terminal_word(
    word: str, structure_word: str
) -> tuple[BorderKind, int | None] | None:
    """The kind and ordinal a border's name says on a structure of
    ``structure_word`` (``case``, ``loop``, ...); ``None`` when it is not a name
    ``terminal_word`` writes."""
    m = _WORD_RE.match(word)
    if m is None:
        return None
    stem, digits = m.groups()
    ordinal = int(digits) if digits else None
    for kind, (kind_stem, numbered) in _TERMINAL_STEM.items():
        if kind_stem != stem or numbered != (ordinal is not None):
            continue
        if stem == "out" and _OUTPUT_KIND_OF_WORD.get(
            structure_word, BorderKind.FRAME_OUTPUT
        ) is not kind:
            continue
        return kind, ordinal
    return None
