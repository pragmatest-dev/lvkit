"""Pinning the text encoding a test reads VIs with.

Verbose lvnet text names the encoding a VI's strings were decoded with on its
``vi`` line, and a language-0 file is decoded with the reading machine's own
encoding. A test that asserts verbose text uses ``pinned_text_encoding`` (or
``pytest.mark.usefixtures``) so its expected text is the same on every machine."""

from __future__ import annotations

import pytest

PINNED_TEXT_ENCODING = "cp1252"


@pytest.fixture
def pinned_text_encoding(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("LVKIT_TEXT_ENCODING", PINNED_TEXT_ENCODING)
    return PINNED_TEXT_ENCODING
