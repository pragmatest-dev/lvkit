"""What a project's ``.lvkit/`` catalog additions change, entry by entry.

A project's catalog entries change what a VI's graph says (terminal indices and
names of a call, unwired defaults, render names), so a result cached for a VI
(a render, a diff, an index row) is stale once an entry the VI uses was edited.
A VI uses a set of :class:`CatalogKey` (``catalog_keys.catalog_keys``); the
project's entries are hashed per key here, and a result records the hash of each
of its keys. An edit to one entry changes the hash of that key only, so only the
results of the VIs that use the key are stale. Shipped entries are never hashed:
lvkit's own fingerprint covers them.

Stdlib-light like :mod:`lvkit.output_cache`: checking a cached result imports
nothing heavy.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Collection, Iterator
from pathlib import Path
from typing import Any, NamedTuple

from ._data import load_primitives, primitive_files

# Each catalog file of a store with its modification time and size (``None``
# for a file that is absent): equal stamps mean the store's catalog files are as
# they were.
StoreStamp = tuple[tuple[str, int | None, int | None], ...]

_CATALOG_DIRS = ("vilib", "openg", "drivers")


class CatalogKey(NamedTuple):
    """One catalog entry a VI looks up. ``kind`` is ``primitive`` (a primResID),
    ``primitive_name`` (a primitive's name as :func:`primitive_name_key` gives
    it: the render finds a primitive by name when its primResID is not listed),
    ``node_type`` (a node class such as ``aBuild``), ``vilib`` (the catalog file
    name of a vi.lib VI, as ``VILibResolver.catalog_file_name`` gives it) or
    ``type`` (a typedef's qualified name)."""

    kind: str
    key: str


def primitive_name_key(name: str) -> str:
    """The form the primitive catalog looks a primitive's name up by: lower case,
    a trailing " function", " vi" or " primitive" left out, spaces and hyphens as
    underscores."""
    n = name.lower().strip()
    for suffix in (" function", " vi", " primitive"):
        if n.endswith(suffix):
            n = n[: -len(suffix)]
    return n.replace(" ", "_").replace("-", "_")


def resolved_store(store: Path | None) -> Path | None:
    return store.resolve() if store is not None else None


def catalog_files(store: Path) -> list[Path]:
    """Every file the catalogs read from ``store``, whether or not it exists:
    the primitive catalog, each vi.lib-format folder's ``_index.json`` with the
    category files it lists, and the typedef catalog."""
    files = list(primitive_files(store / "primitives.json"))
    files.append(store / "primitives.json")
    for subdir in _CATALOG_DIRS:
        files.extend(vilib_catalog_files(store / subdir))
    files.append(store / "vilib" / "_types.json")
    return sorted(set(files))


def store_stamp(store: Path | None) -> StoreStamp:
    """The modification time and size of every file the catalogs read from
    ``store``; a file that is absent is stamped as absent, so adding it changes
    the stamp. Nothing else under ``store`` (a cache folder) is read."""
    if store is None or not store.is_dir():
        return ()
    stamps: list[tuple[str, int | None, int | None]] = []
    for path in catalog_files(store):
        try:
            stat = path.stat()
        except OSError:
            stamps.append((str(path), None, None))
            continue
        stamps.append((str(path), stat.st_mtime_ns, stat.st_size))
    return tuple(stamps)


def vilib_catalog_files(vilib_dir: Path) -> list[Path]:
    """The ``_index.json`` of ``vilib_dir`` and the category files it lists."""
    index_path = vilib_dir / "_index.json"
    files = [index_path]
    try:
        files.extend(path for _category, path in _listed_categories(vilib_dir))
    except (OSError, ValueError):
        pass
    return files


def _listed_categories(vilib_dir: Path) -> Iterator[tuple[str, Path]]:
    index_path = vilib_dir / "_index.json"
    if not index_path.exists():
        return
    with open(index_path, encoding="utf-8") as f:
        index = json.load(f)
    for category, filename in index.get("categories", {}).items():
        yield category, vilib_dir / filename


def iter_category_entries(vilib_dir: Path) -> Iterator[tuple[str, dict[str, Any]]]:
    """``(category, entry data)`` of every entry of the vi.lib catalog files in
    ``vilib_dir``: the files its ``_index.json`` lists, in that order."""
    for category, category_path in _listed_categories(vilib_dir):
        if not category_path.exists():
            continue
        with open(category_path, encoding="utf-8") as f:
            data = json.load(f)
        for entry_data in data.get("entries", []):
            yield category, entry_data


def vi_file_name(name: str) -> str:
    """The file name a catalog name stands for: a name that already ends in a VI
    file extension (``.vi``, or ``.vim`` for a malleable VI) is the file name,
    any other name is the file's name without its extension."""
    return name if name.endswith((".vi", ".vim")) else f"{name}.vi"


def _digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def _collect(store: Path) -> dict[CatalogKey, list[str]]:
    """Every entry the store's files define, under each key a lookup finds it by."""
    parts: dict[CatalogKey, list[str]] = {}

    def add(key: CatalogKey, entry: object) -> None:
        parts.setdefault(key, []).append(_digest(entry))

    prims = load_primitives(store / "primitives.json")
    for prim_id, entry in prims["primitives"].items():
        add(CatalogKey("primitive", str(prim_id)), entry)
        if isinstance(entry, dict) and entry.get("name"):
            add(CatalogKey("primitive_name", primitive_name_key(entry["name"])), entry)
    for node_type, entry in prims["node_types"].items():
        add(CatalogKey("node_type", node_type), entry)
    for subdir in _CATALOG_DIRS:
        for category, entry in iter_category_entries(store / subdir):
            names = [entry.get("name", ""), *entry.get("match_names", [])]
            if entry.get("base_vi"):
                names.append(entry["base_vi"])
            for name in names:
                if name:
                    add(CatalogKey("vilib", vi_file_name(name)), [category, entry])
    types_path = store / "vilib" / "_types.json"
    if types_path.exists():
        with open(types_path, encoding="utf-8") as f:
            for typedef_path, entry in json.load(f).items():
                add(CatalogKey("type", typedef_path), entry)
    return parts


_lock = threading.Lock()
_hashed: dict[Path, tuple[StoreStamp, dict[CatalogKey, str]]] = {}


def project_entry_hashes(store: Path | None) -> dict[CatalogKey, str]:
    """A hash of what the store's files define for each key (empty for no store).
    Kept while the store's JSON files are unchanged."""
    root = resolved_store(store)
    if root is None:
        return {}
    stamp = store_stamp(root)
    with _lock:
        held = _hashed.get(root)
        if held is None or held[0] != stamp:
            try:
                parts = _collect(root)
            except (OSError, ValueError):
                parts = {}
            held = (stamp, {k: _digest(sorted(v)) for k, v in parts.items()})
            _hashed[root] = held
        return held[1]


def catalog_stamp(store: Path | None, keys: Collection[CatalogKey]) -> str:
    """The record kept with a result built from ``keys``: each key with the hash
    of the store's entries for it (``""`` for a key the store defines nothing
    for), as JSON text."""
    hashes = project_entry_hashes(store)
    return json.dumps(
        sorted([k.kind, k.key, hashes.get(k, "")] for k in set(keys)),
        separators=(",", ":"),
    )


def catalog_stamp_fresh(store: Path | None, recorded: object) -> bool:
    """Whether a record made by :func:`catalog_stamp` still holds: the store's
    hash of every recorded key is as it was. No record is fresh."""
    if not isinstance(recorded, str) or not recorded:
        return True
    try:
        rows = json.loads(recorded)
    except ValueError:
        return False
    hashes = project_entry_hashes(store)
    return all(hashes.get(CatalogKey(kind, key), "") == h for kind, key, h in rows)
