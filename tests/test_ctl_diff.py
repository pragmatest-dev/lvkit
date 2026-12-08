"""``lvkit diff`` of two ``.ctl`` controls: the front panels' changes, field by
field, as text, JSON and the viewer's page (no Front Panel tab, as there is no
block diagram). A control against a VI is a usage error."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from lvkit import cli

from .conftest import SAMPLES_ROOT
from .samples import missing_sample

_CLASSES = SAMPLES_ROOT / "JKI-VI-Tester/source/Classes"
_BEFORE = _CLASSES / "TestSuite/suiteStatusChanged--Cluster.ctl"
_AFTER = _CLASSES / "TestResult/testStarted--Cluster.ctl"

needs_samples = pytest.mark.needs_samples
sample_pulled = pytest.mark.skipif(
    missing_sample(_BEFORE) is not None, reason="JKI-VI-Tester sample not pulled"
)


def _diff(monkeypatch: pytest.MonkeyPatch, *argv: object) -> int:
    monkeypatch.setattr(sys, "argv", ["lvkit", "diff", "--no-cache", *map(str, argv)])
    return cli.main()


def test_a_control_against_a_vi_is_a_usage_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    control = tmp_path / "A.ctl"
    control.write_text("x", encoding="utf-8")
    vi = tmp_path / "B.vi"
    vi.write_text("x", encoding="utf-8")
    assert _diff(monkeypatch, control, vi) == 2
    assert capsys.readouterr().err == (
        "Error: cannot diff a control against a VI: A.ctl and B.vi\n"
    )


@needs_samples
@sample_pulled
def test_two_controls_diff_as_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _diff(monkeypatch, _BEFORE, _AFTER) == 0
    assert capsys.readouterr().out == (
        "  Front Panel:\n-   ▭ control suiteStatusChanged\n+   ▭ control testStarted\n"
    )


@needs_samples
@sample_pulled
def test_two_controls_diff_as_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _diff(monkeypatch, "--format", "json", _BEFORE, _AFTER) == 0
    changes = json.loads(capsys.readouterr().out)["changes"]
    assert [(c["change"], c["label"], c["pictures"]) for c in changes] == [
        ("removed", "suiteStatusChanged", ["front-panel"]),
        ("added", "testStarted", ["front-panel"]),
    ]


@needs_samples
@sample_pulled
def test_two_controls_diff_as_the_viewer_page_with_no_tab(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = tmp_path / "ctl.html"
    assert _diff(monkeypatch, "--format", "html", "-o", page, _BEFORE, _AFTER) == 0
    body = page.read_text(encoding="utf-8")
    assert "beforePane" in body and "suiteStatusChanged" in body
    assert 'data-lv-picture="block-diagram"' not in body.split("<script>")[0]
