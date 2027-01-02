"""The ``Configuration`` section of a node's hover panel: a thin divider, the caption
and one left-aligned line per setting, under the panel's terminal map.

``draw.py`` owns the panel and passes in its text size and line height; this module
wraps the lines to the panel's width, says how tall the section is and draws it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .backend import Backend
from .glyph import wrap_label
from .style import Theme

_CAPTION = "Configuration"
_CONTINUATION_INDENT = 8.0  # how far a wrapped line's later rows are set in


@dataclass(frozen=True)
class _Row:
    text: str
    indent: float


@dataclass(frozen=True)
class ConfigurationSection:
    """The section laid out for one panel width; with no rows it takes no room and
    draws nothing."""

    rows: tuple[_Row, ...]
    text_size: float
    line_h: float

    @property
    def height(self) -> float:
        """The height the section adds to the panel: the caption, the rows and the
        room under the last one."""
        if not self.rows:
            return 0.0
        return (len(self.rows) + 1.5) * self.line_h

    def draw(
        self, backend: Backend, theme: Theme, x1: float, x2: float, y: float
    ) -> None:
        """Draw the section from ``y`` down, between ``x1`` and ``x2``."""
        if not self.rows:
            return
        backend.line(x1, y, x2, y, stroke=theme.struct_border, stroke_width=0.5)
        backend.text(
            x1,
            y + self.line_h,
            _CAPTION,
            self.text_size,
            bold=True,
            anchor="start",
            fill=theme.text,
        )
        for i, row in enumerate(self.rows, start=2):
            backend.text(
                x1 + row.indent,
                y + i * self.line_h,
                row.text,
                self.text_size,
                anchor="start",
                fill=theme.text,
            )


def configuration_width(lines: Sequence[str], backend: Backend, size: float) -> float:
    """The width the section takes with no line wrapped."""
    return max(backend.measure_text(text, size) for text in (_CAPTION, *lines))


def layout_configuration(
    lines: Sequence[str],
    width: float,
    backend: Backend,
    text_size: float,
    line_h: float,
) -> ConfigurationSection:
    """``lines`` wrapped to ``width``, the later rows of a wrapped line indented.
    Nothing is cut."""
    rows: list[_Row] = []
    for line in lines:
        if backend.measure_text(line, text_size) <= width:
            rows.append(_Row(line, 0.0))
            continue
        # One row per character is the most a line can take, so none is dropped.
        pieces = wrap_label(
            line, width - _CONTINUATION_INDENT, backend, text_size, len(line)
        )
        rows.extend(
            _Row(piece, _CONTINUATION_INDENT if i else 0.0)
            for i, piece in enumerate(pieces)
        )
    return ConfigurationSection(tuple(rows), text_size, line_h)
