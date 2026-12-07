"""An unnamed type written more than once is defined once (spec §10.2).

A type whose braces carry a list (a cluster's fields, an enum's or ring's items, a
connector pane's slots, a user-event or registration type's parts, a strict
reference's connector pane or value, a map's key and value) that one VI's verbose
text writes two or more times is defined once as ``type '<TypeWord> <n>' :
<definition>`` and written ``'<TypeWord> <n>'`` at every use. The names exist in
lvnet text only; the graph holds the types themselves.

The type writer (``lvnet_type_write.type_text``) reports every such type it writes
through ``written_type``. A document is rendered twice: first with a recorder, which
sees each written type and the list-bearing type it sits in, then with the names it
chose from that record.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from ..string_literal import quote_name

Write = Callable[[], str]


@dataclass
class _Use:
    """One written list-bearing type: its type word, its text, how to write it and
    the list-bearing types written inside it."""

    word: str
    write: Write
    text: str = ""
    children: list[_Use] = field(default_factory=list)


@dataclass(frozen=True)
class NamedRepeat:
    """A repeated type's generated name and the way to write its definition."""

    word: str
    number: int
    write: Write

    @property
    def name(self) -> str:
        return f"{self.word} {self.number}"


class _Recorder:
    def __init__(self) -> None:
        self.roots: list[_Use] = []
        self._open: list[_Use] = []

    def written(self, word: str, write: Write, define: Write) -> str:
        use = _Use(word, define)
        (self._open[-1].children if self._open else self.roots).append(use)
        self._open.append(use)
        try:
            use.text = define()
        finally:
            self._open.pop()
        return use.text


class RepeatTable:
    """The types a document writes repeatedly, by the text of their definition."""

    def __init__(self, named: dict[str, NamedRepeat]):
        self._named = named

    def get(self, text: str) -> NamedRepeat | None:
        return self._named.get(text)


class Naming:
    """Writes the names of a ``RepeatTable`` and notes which ones a document uses."""

    def __init__(self, table: RepeatTable) -> None:
        self._table = table
        self.used: dict[str, NamedRepeat] = {}

    def written(self, word: str, write: Write, define: Write) -> str:
        with plain_types():
            plain = define()
        named = self._table.get(plain)
        if named is None:
            return write()
        self.used[named.name] = named
        return quote_name(named.name)

    def entries(self) -> list[tuple[str, str]]:
        """``(name, definition)`` of every name the text used, directly or inside
        another entry's definition, sorted by type word then number."""
        defined: dict[str, str] = {}
        while True:
            pending = [n for name, n in self.used.items() if name not in defined]
            if not pending:
                break
            for named in pending:
                defined[named.name] = named.write()
        by_name = {n.name: n for n in self.used.values()}
        order = sorted(by_name.values(), key=lambda n: (n.word, n.number))
        return [(n.name, defined[n.name]) for n in order]


_state: ContextVar[_Recorder | Naming | None] = ContextVar(
    "lvnet_repeated_types", default=None
)


def written_type(word: str | None, write: Write, define: Write | None = None) -> str:
    """The text of a type in a type position: ``write()`` unless a recorder or a
    naming is active and the type is one that can be named (``word`` is not None).
    ``define`` writes the type as a definition, the way a control's type is written
    (default ``write``): two uses are one type when their definitions are the same
    text, whatever their positions write, and a name stands for that definition."""
    state = _state.get()
    if state is None or word is None:
        return write()
    return state.written(word, write, define or write)


@contextmanager
def plain_types() -> Iterator[None]:
    """Types written inside are written in full and not recorded: a comparison of
    structures, or text read back without the document's ``types:`` entries."""
    token = _state.set(None)
    try:
        yield
    finally:
        _state.reset(token)


def record_repeats(render: Callable[[], object]) -> RepeatTable:
    """Run ``render`` with a recorder and name every type it writes twice or more."""
    recorder = _Recorder()
    token = _state.set(recorder)
    try:
        render()
    finally:
        _state.reset(token)
    return _name_repeats(recorder.roots)


@contextmanager
def naming(table: RepeatTable) -> Iterator[Naming]:
    """Types written inside use the names of ``table``."""
    state = Naming(table)
    token = _state.set(state)
    try:
        yield state
    finally:
        _state.reset(token)


def _live_count(roots: list[_Use], target: str, named: set[str]) -> int:
    """How many times ``target`` is written when the types in ``named`` are written
    by name: a named type's definition is written once, so what sits inside its
    other uses is not written."""
    count = 0
    defined: set[str] = set()

    def walk(use: _Use) -> None:
        nonlocal count
        if use.text == target:
            count += 1
            return
        if use.text in named:
            if use.text in defined:
                return
            defined.add(use.text)
        for child in use.children:
            walk(child)

    for root in roots:
        walk(root)
    return count


def _preorder(roots: list[_Use]) -> Iterator[_Use]:
    for use in roots:
        yield use
        yield from _preorder(use.children)


def _name_repeats(roots: list[_Use]) -> RepeatTable:
    """Name outer types first: a type inside a repeated outer type is written once
    in the outer's definition, so it is counted again after the outer is named."""
    first: dict[str, _Use] = {}
    for use in _preorder(roots):
        first.setdefault(use.text, use)
    named: set[str] = set()
    for text in sorted(first, key=len, reverse=True):
        if _live_count(roots, text, named) >= 2:
            named.add(text)
    numbers: dict[str, int] = {}
    table: dict[str, NamedRepeat] = {}
    for text, use in first.items():
        if text in named:
            numbers[use.word] = numbers.get(use.word, 0) + 1
            table[text] = NamedRepeat(use.word, numbers[use.word], use.write)
    return RepeatTable(table)
