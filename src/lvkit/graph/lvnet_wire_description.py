"""A wire's description in lvnet (spec §4): verbose writes a ``description "<text>"``
line indented under the first line, in text order, that reads the wire's source.

Writing a source reads the wire's description from the source (``NetRef.description``)
and tags the text it returns; ``expand_wire_descriptions`` then goes through the
finished lines in order and puts the description line under the first line that
carries each source's tag."""

from __future__ import annotations

from .lvnet_grammar import _LVNET_BLOCK_OPEN
from .lvnet_lex import find_top_level
from .lvnet_quoted import scan_quoted_literal, unescape_lvnet_string
from .lvnet_scalar import quote_string
from .lvnet_settings import settings_after_value, split_trailing_group

_DRIVER_OP = " = "
_TAG = "\x00"
_DESCRIPTION_KEYWORD = "description"
_INDENT = "  "


def tag_source(text: str, description: str) -> str:
    """``text`` (a source as written) tagged with the wire's description."""
    if not description:
        return text
    return f"{text}{_TAG}{text}{_TAG}{quote_string(description)}{_TAG}"


def expand_wire_descriptions(lines: list[str]) -> list[str]:
    """``lines`` with every tag removed and a ``description`` line under the first
    line that reads each described source."""
    written: set[str] = set()
    out: list[str] = []
    for line in lines:
        if _TAG not in line:
            out.append(line)
            continue
        head, *rest = line.split(_TAG)
        pending: list[str] = []
        clean = head
        # rest = [source, quoted, tail, source, quoted, tail, ...]
        for k in range(0, len(rest) - 2, 3):
            source, quoted, tail = rest[k], rest[k + 1], rest[k + 2]
            clean += tail
            if source not in written:
                written.add(source)
                pending.append(quoted)
        indent = " " * (len(clean) - len(clean.lstrip(" ")))
        out.append(clean)
        out.extend(
            f"{indent}{_INDENT}{_DESCRIPTION_KEYWORD} {quoted}" for quoted in pending
        )
    return out


def split_wire_descriptions(lines: list[str]) -> tuple[list[str], dict[str, str]]:
    """The lines of an lvnet text without its wire-description lines (the other
    lines with their settings moved after the value, as the parser reads them), and
    each wire's description by the text of its source. A description line under a
    line that reads no source is left in place for the parser to refuse."""
    kept: list[str] = []
    descriptions: dict[str, str] = {}
    last_source: str | None = None
    for line in lines:
        text = line.strip()
        if text.startswith(f"{_DESCRIPTION_KEYWORD} ") and last_source is not None:
            quoted = text[len(_DESCRIPTION_KEYWORD) + 1 :]
            if scan_quoted_literal(quoted, 0) == len(quoted):
                descriptions[last_source] = unescape_lvnet_string(quoted)
                continue
        normalized = settings_after_value(line)
        kept.append(normalized)
        last_source = _source_text(normalized)
    return kept, descriptions


def _source_text(line: str) -> str | None:
    """The source a line reads, without its trailing settings group; None when the
    line reads none."""
    at = find_top_level(line, _DRIVER_OP, quotes="'\"")
    if at < 0 or line.endswith(_LVNET_BLOCK_OPEN):
        return None
    source = line[at + len(_DRIVER_OP) :]
    split = split_trailing_group(source)
    return split[0] if split is not None else source
