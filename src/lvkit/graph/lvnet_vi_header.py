"""The ``vi`` line and the description line of a VI's lvnet text (spec §2, §11.2):
``vi '<name>' [(language=<n>)]:`` and ``description "<text>"``, the first line
inside it."""

from __future__ import annotations

from ..string_literal import quote_name
from .lvnet_cursor import Cursor, indent_len
from .lvnet_grammar import _LVNET_BLOCK_OPEN, _LVNET_INDENT
from .lvnet_lex import read_name
from .lvnet_quoted import LvnetParseError, scan_quoted_literal, unescape_lvnet_string
from .lvnet_scalar import lvnet_literal_token
from .lvnet_settings import lvnet_settings_group, read_trailing_settings
from .netlist_models import VISettings

VI_WORD = "vi"
DESCRIPTION_WORD = "description"
_VI_PREFIX = f"{VI_WORD} "
_DESCRIPTION_PREFIX = f"{_LVNET_INDENT}{DESCRIPTION_WORD} "


def vi_header_text(
    name: str, language: int | None, text_encoding: str | None, *, verbose: bool
) -> str:
    """``vi '<name>' with (language=<n>, text-encoding="<encoding>"):``; both
    settings are verbose only."""
    settings = (
        lvnet_settings_group(VISettings(language, text_encoding)) if verbose else ""
    )
    return f"{_VI_PREFIX}{quote_name(name)}{settings}{_LVNET_BLOCK_OPEN}"


def description_line_text(description: str) -> str:
    """The ``description "<text>"`` line, indented one level."""
    return f"{_DESCRIPTION_PREFIX}{lvnet_literal_token(description)}"


def read_vi_header(line: str) -> tuple[str, int | None, str | None]:
    """``(name, language, text_encoding)`` of a ``vi`` line; each setting is
    ``None`` when the line does not have it."""
    where = "line 1"
    if not line.startswith(_VI_PREFIX) or not line.endswith(_LVNET_BLOCK_OPEN):
        raise LvnetParseError(f"{where}: expected a 'vi <name>:' header, got {line!r}")
    middle = line[len(_VI_PREFIX) : -len(_LVNET_BLOCK_OPEN)]
    head, settings = read_trailing_settings(VISettings, middle, where)
    if not head.startswith("'"):
        raise LvnetParseError(f"{where}: the VI's name is quoted: {line!r}")
    name, end = read_name(head)
    if end != len(head):
        raise LvnetParseError(f"{where}: text after the VI's name: {line!r}")
    if settings is None:
        return name, None, None
    return name, settings.language, settings.text_encoding


def read_description(cursor: Cursor) -> str | None:
    """The VI's description when the next line is its ``description`` line, else
    ``None``."""
    line = cursor.peek()
    if line is None or indent_len(line) != len(_LVNET_INDENT):
        return None
    if not line.startswith(_DESCRIPTION_PREFIX):
        return None
    text = line[len(_DESCRIPTION_PREFIX) :]
    if not text.startswith('"') or scan_quoted_literal(text, 0) != len(text):
        raise LvnetParseError(
            f"line {cursor.line_no}: expected a quoted description: {line!r}"
        )
    cursor.take()
    return unescape_lvnet_string(text)
