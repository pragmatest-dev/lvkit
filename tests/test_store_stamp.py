"""``store_stamp`` stamps exactly the files the catalogs read, so a cache folder
under ``.lvkit/`` is never walked and any catalog file's change is seen."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lvkit.catalog_stamp import store_stamp


def _write(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _store(tmp_path: Path) -> Path:
    store = tmp_path / ".lvkit"
    _write(store / "primitives.json", {"primitives": {}})
    _write(store / "vilib" / "_index.json", {"categories": {"a": "a.json"}})
    _write(store / "vilib" / "a.json", {"entries": []})
    _write(store / "vilib" / "_types.json", {})
    return store


def test_a_cache_folder_is_not_stamped(tmp_path: Path) -> None:
    store = _store(tmp_path)
    before = store_stamp(store)
    _write(store / "cache" / "samples" / "x" / "big.json", {"a": 1})
    assert store_stamp(store) == before
    assert all("samples" not in path for path, _, _ in before)


@pytest.mark.parametrize(
    "relative", ["primitives.json", "vilib/a.json", "vilib/_types.json"]
)
def test_an_edit_to_a_catalog_file_changes_the_stamp(
    tmp_path: Path, relative: str
) -> None:
    store = _store(tmp_path)
    before = store_stamp(store)
    _write(store / relative, {"entries": [], "primitives": {}, "x": "longer"})
    assert store_stamp(store) != before


def test_an_index_that_gains_a_category_stamps_the_new_file(tmp_path: Path) -> None:
    store = _store(tmp_path)
    before = store_stamp(store)
    _write(
        store / "vilib" / "_index.json", {"categories": {"a": "a.json", "b": "b.json"}}
    )
    listed = store_stamp(store)
    assert listed != before
    assert (str(store / "vilib" / "b.json"), None, None) in listed
    _write(store / "vilib" / "b.json", {"entries": []})
    assert store_stamp(store) != listed


@pytest.mark.parametrize(
    "relative", ["primitives.json", "vilib/_types.json", "openg/_index.json"]
)
def test_adding_or_removing_a_catalog_file_changes_the_stamp(
    tmp_path: Path, relative: str
) -> None:
    store = _store(tmp_path)
    path = store / relative
    if path.exists():
        path.unlink()
        assert store_stamp(store) != store_stamp(_store(tmp_path / "other"))
        return
    before = store_stamp(store)
    _write(path, {"categories": {}})
    assert store_stamp(store) != before


def test_removing_a_listed_file_changes_the_stamp(tmp_path: Path) -> None:
    store = _store(tmp_path)
    before = store_stamp(store)
    (store / "vilib" / "a.json").unlink()
    assert store_stamp(store) != before
