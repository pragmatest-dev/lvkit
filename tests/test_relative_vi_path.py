"""A VI given by a relative path finds the same dependencies as by its absolute path."""

from __future__ import annotations

import sys

import pytest

from lvkit import cli

from .samples import SAMPLES_ROOT

_FOLDER = SAMPLES_ROOT / "JKI-EasyXML" / "Source" / "Support" / "Low Level"
_VI = "Format Generic Data to XML Value.vi"


def _lvnet(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    vi: str,
) -> str:
    argv = ["lvkit", "describe", vi, "--no-auto-vilib", "--format", "lvnet", "-v"]
    monkeypatch.setattr(sys, "argv", argv)
    cli.main()
    return capsys.readouterr().out


@pytest.mark.needs_samples
def test_relative_and_absolute_vi_paths_describe_identically(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    if not (_FOLDER / _VI).exists():
        pytest.skip("JKI-EasyXML sample not pulled")
    monkeypatch.chdir(_FOLDER)
    relative = _lvnet(monkeypatch, capsys, _VI)
    absolute = _lvnet(monkeypatch, capsys, str(_FOLDER / _VI))
    assert "missing=True" not in relative
    assert relative == absolute
