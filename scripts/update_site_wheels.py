"""Move pragmatest.com's in-browser render and diff pages to this lvkit.

    uv run python scripts/update_site_wheels.py <site>/public/lvkit

The pages run lvkit in the visitor's browser: ``lvkit-worker.js`` installs the
packages ``lvkit-wheels.json`` names, then runs a few lines of Python that call
lvkit. This runs that Python here, against this lvkit, on VIs from the test corpus.
When it draws them, it copies the versions the VS Code web extension uses
(``editors/vscode/web/wheels.json``, which must name this lvkit) to the site. When it
fails, the site keeps the versions it has.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

from lvkit import __version__

_ROOT = Path(__file__).resolve().parent.parent
_WHEELS = _ROOT / "editors/vscode/web/wheels.json"
_ISSUES = _ROOT / "tests/corpus/issues"
_BEFORE = _ISSUES / "133/Run_before.vi"
_AFTER = _ISSUES / "133/Run_after.vi"

_START = "py.runPython(`\n"
_END = "\n`);"


def worker_python(worker: str) -> str:
    """The Python between ``py.runPython(`` and its closing backtick."""
    start = worker.index(_START) + len(_START)
    code = worker[start : worker.index(_END, start)]
    if "\\" in code or "${" in code:
        raise ValueError("the worker's Python holds a JavaScript escape")
    return code


def check(worker: str) -> None:
    """Render one VI and diff two the way the site does; raise if either fails or
    leaves out a VI's picture. A picture is an ``<svg>`` labelled with its VI's name;
    the page's own scripts hold other ``<svg>`` text."""
    namespace: dict[str, Any] = {"__name__": "site_worker"}
    exec(compile(worker_python(worker), "lvkit-worker.js", "exec"), namespace)  # noqa: S102
    for what, vis in (("render", [_AFTER]), ("diff", [_BEFORE, _AFTER])):
        page = namespace[what](*map(str, vis))
        for vi in vis:
            if f'role="img" aria-label="{vi.name}"' not in page:
                raise RuntimeError(f"the site's {what} did not draw {vi.name}")


def check_version(wheels: list[str]) -> None:
    """Raise unless the list names the lvkit that ``check`` ran."""
    if f"lvkit=={__version__}" not in wheels:
        raise RuntimeError(f"{_WHEELS} does not name lvkit=={__version__}: {wheels}")


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    site = Path(sys.argv[1])
    check_version(json.loads(_WHEELS.read_text(encoding="utf-8"))["wheels"])
    check((site / "lvkit-worker.js").read_text(encoding="utf-8"))
    shutil.copyfile(_WHEELS, site / "lvkit-wheels.json")
    print(f"updated {site / 'lvkit-wheels.json'}")


if __name__ == "__main__":
    main()
