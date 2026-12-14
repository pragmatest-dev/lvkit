"""Single source of truth for the bundled data directory.

lvkit ships JSON mappings (primitives, vi.lib, openg, drivers, enums,
error codes) as package data under ``src/lvkit/data/``. This module is
the one place where that location is computed — every resolver and
loader imports ``data_dir()`` instead of recomputing the path.

Centralizing this means a future move (rename, restructure, or
switch to importlib.resources) only touches one file.

One bundled file is not under ``data/`` in a source checkout: the lvnet
reading guide, a public docs page (``docs/reference/lvnet.md``) that the wheel
carries as ``data/lvnet.md`` (see ``lvnet_guide``).
"""

from __future__ import annotations

import json
from pathlib import Path

# The bundled data directory lives next to this module inside the
# installed package, so a single ``Path(__file__).parent`` works for
# both editable installs (``pip install -e``) and wheel installs.
_DATA_DIR = Path(__file__).parent / "data"


def data_dir() -> Path:
    """Return the bundled data directory path."""
    return _DATA_DIR


def primitive_files(path: Path) -> list[Path]:
    """The JSON files :func:`load_primitives` reads for ``path``: the files of a
    directory, the file itself, or none when ``path`` does not exist."""
    if path.is_dir():
        return sorted(path.glob("*.json"))
    return [path] if path.exists() else []


def load_primitives(path: Path | None = None) -> dict:
    """Load the primitive catalog as one merged ``{metadata, primitives,
    node_types}`` dict.

    The shipped catalog is split into per-NI-category files under
    ``data/primitives/`` (kept small so any one file loads into context);
    this merges them. ``path`` may be that directory, or a single JSON file
    (a project-local ``.lvkit/primitives.json`` override, or a legacy
    monolith). Returns empty sections when nothing is found.
    """
    if path is None:
        path = _DATA_DIR / "primitives"
    metadata: dict = {}
    primitives: dict = {}
    node_types: dict = {}
    for f in primitive_files(path):
        with open(f, encoding="utf-8") as fh:
            d = json.load(fh)
        metadata.update(d.get("metadata", {}))
        primitives.update(d.get("primitives", {}))
        node_types.update(d.get("node_types", {}))
    return {"metadata": metadata, "primitives": primitives, "node_types": node_types}


# The lvnet reading guide is one page, written for the public docs
# (``docs/reference/lvnet.md``). A wheel carries it as ``data/lvnet.md``
# (pyproject ``force-include``); a source checkout reads the docs page itself.
_LVNET_GUIDE_PATHS = (
    _DATA_DIR / "lvnet.md",
    Path(__file__).parents[2] / "docs" / "reference" / "lvnet.md",
)


def lvnet_guide() -> str:
    """Return the lvnet reading guide (Markdown)."""
    for path in _LVNET_GUIDE_PATHS:
        if path.is_file():
            return path.read_text(encoding="utf-8")
    raise FileNotFoundError("the lvnet reading guide is not installed with lvkit")
