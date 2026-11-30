"""Size cap for the per-user cache (``LVKIT_CACHE_MAX_MB``).

The cache grows by one entry per distinct VI built or extracted. The age sweep in
:mod:`lvkit.output_cache` retires builds nobody has used for days; this module
bounds the SIZE instead, for a cache that cannot wait for that (the browser
engine's in-memory file system). With ``LVKIT_CACHE_MAX_MB`` unset nothing here
removes anything.

An entry is the unit the cache itself writes and reads whole:

* a rendered or diffed output together with its ``.meta.json`` (a lookup is a miss
  without either);
* otherwise every file of a directory together (an extracted VI's XML files and
  its meta: a reader treats a missing front-panel file as "no front panel", so the
  files must go as one).

The least recently used entry goes first. Recency is the newest modification time
in the entry, which a cache hit refreshes (``cache_paths.touch_if_stale``), so it
is accurate to about an hour. An entry larger than the cap by itself can never be
kept, so it goes first without pushing out the entries that fit.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

from lvkit import cache_paths

MAX_MB_ENV = "LVKIT_CACHE_MAX_MB"

_META_SUFFIX = ".meta.json"

# The folder a database in use lives in; never trimmed while a process may hold it.
_UNTRIMMED_KINDS = frozenset({"index"})


class _Entry(NamedTuple):
    modified: float
    size: int
    files: tuple[Path, ...]


def max_bytes() -> int | None:
    """The cap from ``LVKIT_CACHE_MAX_MB``, or ``None`` (no cap) when it is unset,
    not a number, or not positive."""
    raw = os.environ.get(MAX_MB_ENV)
    if not raw:
        return None
    try:
        megabytes = float(raw)
    except ValueError:
        return None
    return int(megabytes * 1024 * 1024) if megabytes > 0 else None


def _entry(files: list[Path]) -> _Entry | None:
    modified = 0.0
    size = 0
    kept: list[Path] = []
    for f in files:
        try:
            st = f.stat()
        except OSError:
            continue
        modified = max(modified, st.st_mtime)
        size += st.st_size
        kept.append(f)
    return _Entry(modified, size, tuple(kept)) if kept else None


def _entries_in(directory: Path, names: list[str]) -> Iterator[_Entry]:
    """The entries made of the files ``names`` of one ``directory``."""
    present = set(names)
    pairs = [
        n for n in names
        if n.endswith(_META_SUFFIX) and n[: -len(_META_SUFFIX)] in present
    ]
    groups: list[list[Path]]
    if pairs:
        paired = {n for p in pairs for n in (p, p[: -len(_META_SUFFIX)])}
        groups = [
            [directory / n[: -len(_META_SUFFIX)], directory / n] for n in sorted(pairs)
        ]
        groups += [[directory / n] for n in sorted(present - paired)]
    else:
        groups = [[directory / n for n in sorted(names)]]
    for group in groups:
        entry = _entry(group)
        if entry is not None:
            yield entry


def _trim_roots(root: Path) -> list[Path]:
    roots = [
        d
        for d in cache_paths.fp_dirs(root)
        if d.parent.name not in _UNTRIMMED_KINDS
    ]
    roots += [root / "llb", root / "lvclass"]
    return [d for d in roots if d.is_dir()]


def _all_entries(root: Path) -> list[_Entry]:
    entries: list[_Entry] = []
    for top in _trim_roots(root):
        for dirpath, _, names in os.walk(top):
            if names:
                entries.extend(_entries_in(Path(dirpath), names))
    return entries


def _remove(entry: _Entry, root: Path) -> None:
    for f in entry.files:
        try:
            f.unlink()
        except OSError:
            pass
    # Drop folders the removal emptied, up to (not including) the cache root.
    parent = entry.files[0].parent
    while parent != root and parent.is_dir():
        try:
            parent.rmdir()
        except OSError:
            break
        parent = parent.parent


def trim_cache() -> int:
    """Bring the cache under ``LVKIT_CACHE_MAX_MB``; return the bytes removed.
    A no-op (0) when the variable is unset. Best-effort: a cache problem never
    breaks the command that called it."""
    cap = max_bytes()
    if cap is None:
        return 0
    try:
        root = cache_paths.global_cache_root()
        entries = _all_entries(root)
        total = sum(e.size for e in entries)
        removed = 0
        # Entries that cannot fit even alone first, then least recently used.
        order = sorted(
            entries,
            key=lambda e: (e.size <= cap, e.modified, str(e.files[0])),
        )
        for entry in order:
            if total <= cap:
                break
            _remove(entry, root)
            total -= entry.size
            removed += entry.size
        return removed
    except OSError:
        return 0
