"""Detect f-strings that Python 3.11 cannot read.

Python 3.12 allows an f-string to hold, inside its braces, a string that opens
with the f-string's own quote. ``ast.unparse`` on Python 3.12.0 to 3.12.8 writes
that form (fixed in 3.12.9), for example ``f'{name}:{'setUp'}.vi'``; Python 3.11
reads the inner quote as the end of the f-string and raises ``SyntaxError``.
Python 3.11 and 3.12.9 or later write the other quote inside the braces.

``generate`` uses these checks to warn when the Python running it wrote modules
that Python 3.11 cannot import.
"""

from __future__ import annotations

import io
import platform
import sys
import tokenize
from pathlib import Path

from lvkit.long_paths import display_path

_PREFIX_LETTERS = "rRbBfFuU"
_TRIPLE_QUOTES = ("'''", '"""')


def writes_unreadable_fstrings(
    version: tuple[int, int, int] = sys.version_info[:3],
) -> bool:
    """True for the Python versions whose ``ast.unparse`` writes the form."""
    return (3, 12, 0) <= version < (3, 12, 9)


def _quote_of(token_text: str) -> str:
    """The opening quote of a string or f-string start token, prefix removed."""
    rest = token_text.lstrip(_PREFIX_LETTERS)
    for triple in _TRIPLE_QUOTES:
        if rest.startswith(triple):
            return triple
    return rest[:1]


def _is_unreadable_on_311(outer: str, inner: str) -> bool:
    """True when Python 3.11 reads ``inner`` as the end of the ``outer`` f-string."""
    return inner[0] == outer[0] and (len(outer) == 1 or len(inner) == 3)


def reuses_outer_quote(source: str) -> bool:
    """True when an f-string in ``source`` holds, inside its braces, a string (or a
    nested f-string) that opens with a quote Python 3.11 reads as the f-string's
    end. Needs the Python 3.12 tokenizer; on 3.11 it finds nothing."""
    open_quotes: list[str] = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.STRING and open_quotes:
                if _is_unreadable_on_311(open_quotes[-1], _quote_of(token.string)):
                    return True
            elif token.type == getattr(tokenize, "FSTRING_START", None):
                quote = _quote_of(token.string)
                if open_quotes and _is_unreadable_on_311(open_quotes[-1], quote):
                    return True
                open_quotes.append(quote)
            elif token.type == getattr(tokenize, "FSTRING_END", None):
                open_quotes.pop()
    except (tokenize.TokenError, SyntaxError):
        return False
    return False


def warn_python_311_fstrings(package_root: Path) -> None:
    """Warn once when this Python wrote a module Python 3.11 cannot read: Python
    3.12.0 to 3.12.8 write a string inside an f-string's braces with the f-string's
    own quote (fixed in 3.12.9)."""
    if not writes_unreadable_fstrings():
        return
    unreadable = [
        path
        for path in sorted(package_root.rglob("*.py"))
        if reuses_outer_quote(path.read_text(encoding="utf-8"))
    ]
    if unreadable:
        print(
            f"warning: Python {platform.python_version()} wrote {len(unreadable)} "
            "generated modules with an f-string Python 3.11 cannot read (the "
            f"first is {display_path(unreadable[0])}). They run on Python 3.12 "
            "and later; to run them on Python 3.11, generate with Python 3.12.9 "
            "or later.",
            file=sys.stderr,
        )
