"""The lvnet token scanner (spec §2.2): quoted names and strings, the end of a
type, and the one split of a text at a separator outside quotes and brackets.

A token's kind is decided by its form. A name is ``'…'``, a string ``"…"``; both
escape ``\\``, ``\\n``, ``\\r``, ``\\t``, their own quote and ``\\xHH``. A type is a
word with optional brackets (``Array{I32, dimensions=2}``), a quoted name or ``?``.
"""

from __future__ import annotations

import re

from .lvnet_quoted import (
    LvnetParseError,
    scan_quoted_literal,
    unescape_lvnet_string,
)

_NAME_QUOTE = "'"
_STRING_QUOTE = '"'
_OPEN = "{[("
_CLOSE = "}])"
_LINE_OPEN = "{["
_LINE_CLOSE = "}]"
_UID_RE = re.compile(r"#(?:fp)?\d+")


def scan_name(text: str, start: int) -> int:
    """The index one past the closing quote of the name that opens at
    ``text[start] == "'"``."""
    i = start + 1
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == _NAME_QUOTE:
            return i + 1
        i += 1
    raise LvnetParseError(f"unterminated quoted name: {text[start:]!r}")


def scan_name_handle(text: str, start: int) -> int | None:
    """The index one past the ``'<name>'#<uid>`` that opens at ``text[start]``, or
    ``None`` when the text there is not one: it does not open with a quote, the
    quote never closes, or ``#`` and at least one digit do not follow it."""
    if text[start : start + 1] != _NAME_QUOTE:
        return None
    try:
        end = scan_name(text, start)
    except LvnetParseError:
        return None
    return scan_uid(text, end)


def scan_uid(text: str, start: int) -> int | None:
    """The index one past the ``#<digits>`` (``#fp<digits>`` for a control that has
    no block-diagram terminal) at ``text[start]``, or ``None`` when the text there
    is not one."""
    found = _UID_RE.match(text, start)
    return None if found is None else found.end()


def unescape_name(token: str) -> str:
    """The text of a ``'…'`` name token."""
    if len(token) < 2 or token[0] != _NAME_QUOTE or token[-1] != _NAME_QUOTE:
        raise LvnetParseError(f"not a quoted name: {token!r}")
    swapped = (
        _STRING_QUOTE
        + token[1:-1].replace('"', '\\"').replace("\\'", "'")
        + _STRING_QUOTE
    )
    return unescape_lvnet_string(swapped)


def read_name(text: str, start: int = 0) -> tuple[str, int]:
    """``(the name, the index after it)`` of the name token at ``text[start]``."""
    if text[start : start + 1] != _NAME_QUOTE:
        raise LvnetParseError(f"expected a quoted name at {text[start:]!r}")
    end = scan_name(text, start)
    return unescape_name(text[start:end]), end


def _skip_quoted(text: str, i: int, quotes: str) -> int:
    """The index after the quoted token at ``text[i]``, or ``i`` when no quote
    of ``quotes`` opens there."""
    ch = text[i]
    if ch == _STRING_QUOTE and ch in quotes:
        return scan_quoted_literal(text, i)
    if ch == _NAME_QUOTE and ch in quotes:
        return scan_name(text, i)
    return i


def find_top_level(text: str, token: str, *, quotes: str = _STRING_QUOTE) -> int:
    """The index of the first ``token`` outside every quoted token of ``quotes``
    and at bracket depth zero, or ``-1``. A line is scanned with string quotes
    and ``{ [`` brackets, so a bare name holding an apostrophe never opens a
    name; inside a type both quotes are read (``quotes="'\\""``) and ``( )``
    count as brackets too."""
    opens = _OPEN if _NAME_QUOTE in quotes else _LINE_OPEN
    closes = _CLOSE if _NAME_QUOTE in quotes else _LINE_CLOSE
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        skipped = _skip_quoted(text, i, quotes)
        if skipped != i:
            i = skipped
            continue
        if depth == 0 and text.startswith(token, i):
            return i
        ch = text[i]
        if ch in opens:
            depth += 1
        elif ch in closes:
            depth -= 1
        i += 1
    return -1


def split_top_level(text: str, sep: str, *, quotes: str = "'\"") -> list[str]:
    """``text`` split at every ``sep`` outside quoted tokens and brackets, each
    part stripped; no parts for an empty text."""
    parts: list[str] = []
    rest = text
    while True:
        at = find_top_level(rest, sep, quotes=quotes)
        if at == -1:
            break
        parts.append(rest[:at].strip())
        rest = rest[at + len(sep) :]
    tail = rest.strip()
    if tail or parts:
        parts.append(tail)
    return parts


_KEYWORD_PART = re.compile(r"^([a-z][a-z0-9-]*)=(.*)$", re.DOTALL)


def keyword_part(part: str) -> tuple[str, str] | None:
    """``(keyword, value text)`` of a part written ``<keyword>=<value>``
    (``word-length=32``), None for a part that stands by position: its first
    character says (a keyword starts with a lowercase letter; a type, a quoted
    name and ``?`` do not)."""
    found = _KEYWORD_PART.match(part.strip())
    return None if found is None else (found.group(1), found.group(2).strip())


def scan_type(text: str, start: int = 0) -> int:
    """The index one past the type that begins at ``text[start]``: ``?`` (with its
    ``(…)``), a quoted name, or a word with its ``{…}``."""
    n = len(text)
    i = start
    if i >= n:
        raise LvnetParseError("expected a type, found the end of the line")
    ch = text[i]
    if ch == _NAME_QUOTE:
        return scan_name(text, i)
    if ch == "?":
        i += 1
        opener = "("
    elif ch.isalpha():
        i += 1
        while i < n and text[i].isalnum():
            i += 1
        opener = "{"
    else:
        raise LvnetParseError(f"expected a type at {text[start:]!r}")
    if i < n and text[i] == opener:
        return _scan_bracketed(text, i)
    return i


def _scan_bracketed(text: str, start: int) -> int:
    depth = 0
    i = start
    n = len(text)
    while i < n:
        skipped = _skip_quoted(text, i, "'\"")
        if skipped != i:
            i = skipped
            continue
        ch = text[i]
        if ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise LvnetParseError(f"unclosed bracket in type: {text[start:]!r}")


def split_type_prefix(text: str) -> tuple[str, str]:
    """``(the type, what follows it)`` of ``text``, which starts with a type
    (leading spaces are skipped); what follows starts at its first character."""
    stripped = text.lstrip()
    end = scan_type(stripped)
    return stripped[:end], stripped[end:]


_MASK = "_"


def mask_terminal_names(text: str) -> str:
    """``text`` with every quoted name a ``::`` introduces (a node terminal's
    token, ``H::'x = 0?'.'y'@2``) and every ``'<name>'#<uid>`` handle blanked out to
    ``_``, character for character, so a scan for a separator reads the line's own
    text only. Other names are bare in a line and may hold an apostrophe, so only
    these are read as quoted; a handle is one only where a token starts (the
    start of the text or after a space or ``(``)."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == _STRING_QUOTE:
            end = scan_quoted_literal(text, i)
            out.append(text[i:end])
            i = end
            continue
        if ch == _NAME_QUOTE and (i == 0 or text[i - 1] in " ("):
            end = scan_name_handle(text, i)
            if end is not None:
                out.append(_MASK * (end - i))
                i = end
                continue
        out.append(ch)
        i += 1
        if ch == ":" and text[i : i + 1] == ":":
            out.append(":")
            i += 1
            while text[i : i + 1] == _NAME_QUOTE:
                end = scan_name(text, i)
                out.append(_MASK * (end - i))
                i = end
                if text[i : i + 1] == "." and text[i + 1 : i + 2] == _NAME_QUOTE:
                    out.append(".")
                    i += 1
                else:
                    break
    return "".join(out)
