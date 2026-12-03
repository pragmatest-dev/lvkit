"""The Python the web extension runs inside Pyodide (``editors/vscode/web/
extension.js``), executed here as the JavaScript template would hand it over.

The glue calls the output cache's functions by name and with keyword arguments, so
this is what keeps it in step with ``output_cache.py``: a renamed or newly required
argument fails here instead of in a browser.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from .conftest import SAMPLES_ROOT

_EXTENSION = Path(__file__).resolve().parent.parent / "editors/vscode/web/extension.js"
_CORPUS_VI = (
    Path(__file__).resolve().parent / "corpus/issues/36/bundle-unbundle-names.vi"
)
_CTL = (
    SAMPLES_ROOT
    / "ni-labview-icon-editor/vi.lib/LabVIEW Icon API/API_Test Settings.ctl"
)

# The worker is itself a template literal in the extension, so its own backticks
# are escaped in the file.
_START = "pyodide.runPython(\\`\n"
_END = "\n\\`);"


def _glue_source() -> str:
    """The Python between ``pyodide.runPython(`` and its closing backtick. It holds
    no backslash and no backtick, so the template literals hand it over as it
    stands in the file."""
    text = _EXTENSION.read_text(encoding="utf-8")
    start = text.index(_START) + len(_START)
    code = text[start : text.index(_END, start)]
    assert "\\" not in code and "`" not in code and "${" not in code
    return code


class _JsArray:
    """What Pyodide hands ``_diff``: an object whose ``to_py()`` gives the bytes."""

    def __init__(self, data: bytes) -> None:
        self._data = data

    def to_py(self) -> bytes:
        return self._data


@pytest.fixture
def glue(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The glue's namespace, with its cache and its ``/proj`` and ``/tmp`` folders
    moved under ``tmp_path``."""
    monkeypatch.setenv("LVKIT_CACHE_DIR", str(tmp_path / "cache"))
    code = _glue_source()
    for fixed in ("/tmp/lvkitcache", '"/proj', '"/tmp/before"', '"/tmp/after"'):
        assert fixed.replace('"', "") in code, fixed
    code = code.replace("/tmp/lvkitcache", (tmp_path / "cache").as_posix())
    code = code.replace('"/proj', f'"{(tmp_path / "proj").as_posix()}')
    code = code.replace('"/tmp/before"', f'"{(tmp_path / "before").as_posix()}"')
    code = code.replace('"/tmp/after"', f'"{(tmp_path / "after").as_posix()}"')
    (tmp_path / "proj").mkdir()
    namespace: dict[str, Any] = {"__name__": "lvkit_web_glue"}
    exec(compile(code, str(_EXTENSION), "exec"), namespace)  # noqa: S102
    namespace["proj"] = tmp_path / "proj"
    return namespace


def test_a_vi_renders_to_the_tabbed_page_and_the_probe_finds_it(
    glue: dict[str, Any],
) -> None:
    vi = glue["proj"] / "bundle-unbundle-names.vi"
    shutil.copy(_CORPUS_VI, vi)

    assert glue["_probe"](str(vi)) == ""
    page = glue["_render"](str(vi))

    assert isinstance(page, str)
    assert 'data-lv-picture="block-diagram"' in page
    assert 'data-lv-picture="front-panel"' in page
    assert glue["_probe"](str(vi)) == page


def test_a_diff_renders_a_page(glue: dict[str, Any]) -> None:
    data = _CORPUS_VI.read_bytes()

    page = glue["_diff"](
        _JsArray(data), _JsArray(data), "", "", ".vi", "bundle-unbundle-names.vi"
    )

    assert isinstance(page, str)
    assert page.lstrip().startswith("<!doctype html>")


@pytest.mark.needs_samples
def test_a_control_renders_to_its_front_panel_page(glue: dict[str, Any]) -> None:
    ctl = glue["proj"] / "control.ctl"
    shutil.copy(_CTL, ctl)

    page = glue["_render"](str(ctl))

    assert "<svg" in page
    assert 'class="lv-picture"' not in page
    assert glue["_probe"](str(ctl)) == page


@pytest.mark.needs_samples
def test_a_control_diff_renders_a_page_with_no_tab(glue: dict[str, Any]) -> None:
    data = _CTL.read_bytes()

    page = glue["_diff"](_JsArray(data), _JsArray(data), "", "", ".ctl", "control.ctl")

    assert isinstance(page, str)
    assert page.lstrip().startswith("<!doctype html>")
    assert 'data-lv-picture="front-panel"' not in page.split("<script>")[0]
