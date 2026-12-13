"""Which border of a structure a net is, and the word lvnet writes for it.

A structure's border supplies values to the diagram: an output tunnel, a shift
register, a loop's iteration terminal, a Stacked Sequence local, the output ports
of an In Place Element structure, an Event Structure's dynamic terminal and
timeout, a wire into the structure itself.
``StructureTerminal`` (``netlist_models``) names the structure, the kind of border
and its ordinal; this module holds the kinds and how each is written, once.
"""

from __future__ import annotations

import re
from enum import Enum

from .structure_words import (
    CASE_WORD,
    FOR_LOOP_WORD,
    IN_PLACE_WORD,
    TIMED_LOOP_WORD,
    WHILE_LOOP_WORD,
)


class BorderKind(Enum):
    """One member per kind of structure-border value a net can be."""

    CASE_OUTPUT = "case output tunnel"
    LOOP_OUTPUT = "loop output tunnel"
    SHIFT_REGISTER = "shift register"
    SHIFT_OUT = "shift register output"
    ITERATION = "iteration terminal"
    SELECTOR = "case selector terminal"
    COUNT = "For Loop count terminal"
    PARALLEL_INSTANCES = "For Loop parallel instances terminal"
    CONDITION = "loop conditional terminal"
    FRAME_OUTPUT = "frame output tunnel"
    EVENT_DYNAMIC = "Event Structure dynamic terminal"
    EVENT_TIMEOUT = "Event Structure timeout terminal"
    TIMING = "Timed structure timing terminal"
    SEQUENCE_LOCAL = "sequence local"
    IN_PLACE_OUTPUT = "In Place Element output"
    STRUCTURE_INPUT = "structure input tunnel"


# The word after the structure's own (``out`` in ``case-structure#7::out0``) and
# whether a number follows it.
_TERMINAL_STEM: dict[BorderKind, tuple[str, bool]] = {
    BorderKind.CASE_OUTPUT: ("out", True),
    BorderKind.LOOP_OUTPUT: ("out", True),
    BorderKind.FRAME_OUTPUT: ("out", True),
    BorderKind.IN_PLACE_OUTPUT: ("out", True),
    BorderKind.SHIFT_REGISTER: ("shift", True),
    BorderKind.ITERATION: ("i", False),
    BorderKind.SELECTOR: ("selector", False),
    BorderKind.COUNT: ("N", False),
    BorderKind.PARALLEL_INSTANCES: ("P", False),
    BorderKind.CONDITION: ("condition", False),
    BorderKind.EVENT_DYNAMIC: ("dynamic", False),
    BorderKind.EVENT_TIMEOUT: ("timeout", False),
    BorderKind.TIMING: ("timing", False),
    BorderKind.SEQUENCE_LOCAL: ("local", True),
    BorderKind.STRUCTURE_INPUT: ("in", True),
}

SHIFT_OUT_SUFFIX = "-out"
SHIFT_BACK_INFIX = "-back"

# Which ``out<k>`` kind each structure word's output tunnels are; a Sequence,
# Disable or Event structure's are frame outputs.
_OUTPUT_KIND_OF_WORD: dict[str, BorderKind] = {
    CASE_WORD: BorderKind.CASE_OUTPUT,
    FOR_LOOP_WORD: BorderKind.LOOP_OUTPUT,
    WHILE_LOOP_WORD: BorderKind.LOOP_OUTPUT,
    TIMED_LOOP_WORD: BorderKind.LOOP_OUTPUT,
    IN_PLACE_WORD: BorderKind.IN_PLACE_OUTPUT,
}

_WORD_RE = re.compile(r"^([A-Za-z]+?)(\d*)$")
_SHIFT_OUT_RE = re.compile(rf"^shift(\d+){SHIFT_OUT_SUFFIX}$")
_SHIFT_BACK_RE = re.compile(rf"^shift(\d+){SHIFT_BACK_INFIX}(\d+)$")


def terminal_word(kind: BorderKind, ordinal: int | None, back: int = 0) -> str:
    """The border's name after the structure's: ``out0``, ``shift1``,
    ``shift1-back2``, ``shift1-out``, ``i``, ``dynamic``."""
    if kind is BorderKind.SHIFT_OUT:
        return f"shift{ordinal}{SHIFT_OUT_SUFFIX}"
    stem, numbered = _TERMINAL_STEM[kind]
    if numbered != (ordinal is not None):
        raise ValueError(
            f"a {kind.value} {'has' if numbered else 'has no'} ordinal, got {ordinal!r}"
        )
    if back and kind is not BorderKind.SHIFT_REGISTER:
        raise ValueError(f"a {kind.value} has no earlier elements, got back={back}")
    text = f"{stem}{ordinal}" if numbered else stem
    return f"{text}{SHIFT_BACK_INFIX}{back}" if back else text


def parse_terminal_word(
    word: str, structure_word: str
) -> tuple[BorderKind, int | None, int] | None:
    """The kind, ordinal and element a border's name says on a structure of
    ``structure_word`` (``case-structure``, ``while-loop``, ...); ``None`` when it
    is not a name ``terminal_word`` writes."""
    found = _SHIFT_OUT_RE.match(word)
    if found is not None:
        return BorderKind.SHIFT_OUT, int(found[1]), 0
    found = _SHIFT_BACK_RE.match(word)
    if found is not None:
        return BorderKind.SHIFT_REGISTER, int(found[1]), int(found[2])
    m = _WORD_RE.match(word)
    if m is None:
        return None
    stem, digits = m.groups()
    ordinal = int(digits) if digits else None
    for kind, (kind_stem, numbered) in _TERMINAL_STEM.items():
        if kind_stem != stem or numbered != (ordinal is not None):
            continue
        if (
            stem == "out"
            and _OUTPUT_KIND_OF_WORD.get(structure_word, BorderKind.FRAME_OUTPUT)
            is not kind
        ):
            continue
        return kind, ordinal, 0
    return None
