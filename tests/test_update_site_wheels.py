"""``scripts/update_site_wheels.py``: the site moves to this lvkit only when the
Python its worker runs draws the VIs, and only to the lvkit that was run.
"""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest

import lvkit

_REPO = Path(__file__).resolve().parent.parent
_SCRIPT = _REPO / "scripts/update_site_wheels.py"
_WHEELS = _REPO / "editors/vscode/web/wheels.json"
_OLD = '{"wheels": ["lvkit==0.0.1"]}'

_WORKER = """
  py.runPython(`
import tempfile
from pathlib import Path
from lvkit.cache_paths import LibraryRoots
from lvkit.output_cache import cached_diff, diff_options_tag
from lvkit.render import build_render_viewer

def render(path):
    return build_render_viewer(PICTURE, title=Path(path).name)

def diff(before, after):
    return cached_diff(
        Path(before), Path(after), fmt="html",
        options=diff_options_tag("html", False, None, None),
        version="test", roots=LibraryRoots(),
    ).body
`);
"""
_PICTURE = """'<svg role="img" aria-label="Run_after.vi"></svg>'"""


def _run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, picture: str
) -> tuple[Path, str]:
    monkeypatch.setenv("LVKIT_CACHE_DIR", str(tmp_path / "cache"))
    site = tmp_path / "site"
    site.mkdir()
    worker = _WORKER.replace("PICTURE", picture)
    (site / "lvkit-worker.js").write_text(worker, encoding="utf-8")
    wheels = site / "lvkit-wheels.json"
    wheels.write_text(_OLD, encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [str(_SCRIPT), str(site)])
    error = ""
    try:
        runpy.run_path(str(_SCRIPT), run_name="__main__")
    except RuntimeError as e:
        error = str(e)
    return wheels, error


def test_a_worker_that_draws_moves_the_site(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wheels, error = _run(tmp_path, monkeypatch, _PICTURE)
    assert error == ""
    assert wheels.read_bytes() == _WHEELS.read_bytes()


def test_a_page_without_the_vi_leaves_the_site_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wheels, error = _run(tmp_path, monkeypatch, "''")
    assert error == "the site's render did not draw Run_after.vi"
    assert wheels.read_text(encoding="utf-8") == _OLD


def test_a_list_naming_another_lvkit_leaves_the_site_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lvkit, "__version__", "9.9.9")
    wheels, error = _run(tmp_path, monkeypatch, _PICTURE)
    assert "does not name lvkit==9.9.9" in error
    assert wheels.read_text(encoding="utf-8") == _OLD
