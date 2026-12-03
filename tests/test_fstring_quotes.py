"""Tests for the Python 3.11 f-string readability warning."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from lvkit.codegen import fstring_quotes
from lvkit.codegen.fstring_quotes import reuses_outer_quote, writes_unreadable_fstrings

needs_312 = pytest.mark.skipif(
    sys.version_info < (3, 12), reason="needs the Python 3.12 tokenizer"
)

BAD = "x = f'{name}:{'setUp'}.vi'\n"
CLEAN = "x = f\"{name}:{'setUp'}.vi\"\n"


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ((3, 11, 9), False),
        ((3, 12, 0), True),
        ((3, 12, 8), True),
        ((3, 12, 9), False),
        ((3, 13, 0), False),
    ],
)
def test_writes_unreadable_fstrings(
    version: tuple[int, int, int], expected: bool
) -> None:
    assert writes_unreadable_fstrings(version) is expected


@needs_312
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (BAD, True),
        (CLEAN, False),
        ("x = f'''{'a'}'''\n", False),
        ('x = f"{a:>{width}}"\n', False),
        ("x = f'{f\"{1}\"}'\n", False),
        ('x = f"{f"{1}"}"\n', True),
        ("x = 'plain'\n", False),
        ("x = rf'{'a'}'\n", True),
    ],
)
def test_reuses_outer_quote(source: str, expected: bool) -> None:
    assert reuses_outer_quote(source) is expected


@needs_312
def test_warns_once_with_count_and_first_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "bad_module.py").write_text(BAD, encoding="utf-8")
    (tmp_path / "clean_module.py").write_text(CLEAN, encoding="utf-8")
    monkeypatch.setattr(fstring_quotes, "writes_unreadable_fstrings", lambda: True)
    fstring_quotes.warn_python_311_fstrings(tmp_path)
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("warning: Python ")
    assert "1 generated modules" in lines[0]
    assert "bad_module.py" in lines[0]


@needs_312
def test_silent_when_python_writes_readable_fstrings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "bad_module.py").write_text(BAD, encoding="utf-8")
    monkeypatch.setattr(fstring_quotes, "writes_unreadable_fstrings", lambda: False)
    fstring_quotes.warn_python_311_fstrings(tmp_path)
    assert capsys.readouterr().err == ""
