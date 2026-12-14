"""The terminal slots of the primitives #341's appendix lists: each terminal of a
catalog entry sits at the slot (``parmIndex``) a saved diagram stores it at, not at
its position in the list. The appendix, ``tests/data/primitive_slots_341.json``,
maps each primitive id to ``{slot: terminal name}``."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lvkit._data import data_dir

_APPENDIX = json.loads(
    (Path(__file__).parent / "data" / "primitive_slots_341.json").read_text(
        encoding="utf-8"
    )
)


def _catalog() -> dict[str, dict]:
    entries: dict[str, dict] = {}
    for path in sorted((data_dir() / "primitives").glob("*.json")):
        if path.name == "_meta.json":
            continue
        entries.update(json.loads(path.read_text(encoding="utf-8"))["primitives"])
    return entries


_CATALOG = _catalog()


# Two terminals the appendix names with a shorter label than the catalog's, which
# carries the default NI's page shows (the slot is the same).
_CATALOG_LABELS = {
    ("8000", "10"): 'machine name ("": open local reference)',
    ("8207", "4"): "error in (no error)",
}


@pytest.mark.parametrize("prim_id", sorted(_APPENDIX, key=int))
def test_each_terminal_sits_at_the_slot_the_appendix_gives(prim_id: str) -> None:
    entry = _CATALOG[prim_id]
    slots = {str(t["index"]): t["name"] for t in entry["terminals"]}
    expected = {
        slot: _CATALOG_LABELS.get((prim_id, slot), name)
        for slot, name in _APPENDIX[prim_id].items()
    }
    assert slots == expected, entry["name"]
