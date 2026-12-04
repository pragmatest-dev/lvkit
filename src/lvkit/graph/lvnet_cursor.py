"""A position into an lvnet text's lines, shared by every reader of a section."""

from __future__ import annotations


class Cursor:
    """A position into the text's ``splitlines()`` list -- shared by every
    parsing function so nested constructs (a case frame's own body, a
    node's own terminal block) can consume exactly as many lines as they
    need and hand control back to their caller."""

    __slots__ = ("lines", "pos")

    def __init__(self, lines: list[str], pos: int = 0) -> None:
        self.lines = lines
        self.pos = pos

    @property
    def line_no(self) -> int:
        return self.pos + 1

    def peek(self) -> str | None:
        return self.lines[self.pos] if self.pos < len(self.lines) else None

    def take(self) -> str:
        line = self.lines[self.pos]
        self.pos += 1
        return line


def indent_len(line: str) -> int:
    """The number of spaces a line is indented by."""
    return len(line) - len(line.lstrip(" "))
