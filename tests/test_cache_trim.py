"""The cache size cap (:mod:`lvkit.cache_trim`, env ``LVKIT_CACHE_MAX_MB``).

The autouse ``_hermetic_cache`` fixture (conftest) points ``LVKIT_CACHE_DIR`` at a
per-test tmp dir. Entries are laid out the way the cache writes them: a rendered
output plus its ``.meta.json`` in one folder, and an extracted VI's XML files plus
its meta in one slot folder.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from lvkit import cache_paths, cache_trim, output_cache
from lvkit.cache_paths import LibraryRoots

MB = 1024 * 1024


def _file(path: Path, size: int, age_s: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    t = path.stat().st_mtime - age_s
    os.utime(path, (t, t))
    return path


def _render_entry(pool: Path, name: str, size: int, age_s: float) -> list[Path]:
    """A flat-pool render: ``<name>.html`` and its meta."""
    return [
        _file(pool / f"{name}.html", size, age_s),
        _file(pool / f"{name}.html.meta.json", 10, age_s),
    ]


def _extract_slot(fp: Path, slot: str, size: int, age_s: float) -> list[Path]:
    d = fp / slot
    return [
        _file(d / "vi_BDHb.xml", size, age_s),
        _file(d / "vi_FPHb.xml", size, age_s + 100),
        _file(d / "vi.meta.json", 10, age_s),
    ]


def _exists(files: list[Path]) -> list[bool]:
    return [f.exists() for f in files]


@pytest.fixture
def cache() -> Path:
    return cache_paths.global_cache_root()


def test_unset_removes_nothing(cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(cache_trim.MAX_MB_ENV, raising=False)
    pool = cache / "adhoc" / "render" / "fp"
    entry = _render_entry(pool, "a", MB, 10)
    assert cache_trim.trim_cache() == 0
    assert all(_exists(entry))


@pytest.mark.parametrize("value", ["", "abc", "0", "-3"])
def test_unusable_value_means_no_cap(
    cache: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(cache_trim.MAX_MB_ENV, value)
    entry = _render_entry(cache / "adhoc" / "render" / "fp", "a", MB, 10)
    assert cache_trim.trim_cache() == 0
    assert all(_exists(entry))


def test_least_recently_used_goes_first(
    cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pool = cache / "adhoc" / "render" / "fp"
    old = _render_entry(pool, "old", MB, 300)
    mid = _render_entry(pool, "mid", MB, 200)
    new = _render_entry(pool, "new", MB, 100)
    monkeypatch.setenv(cache_trim.MAX_MB_ENV, "2.5")
    removed = cache_trim.trim_cache()
    assert removed == MB + 10
    assert _exists(old) == [False, False]
    assert all(_exists(mid))
    assert all(_exists(new))


def test_extracted_vi_is_removed_whole_with_its_meta(
    cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fp = cache / "adhoc" / "extract" / "fp"
    old = _extract_slot(fp, "vi-old", MB, 300)
    new = _extract_slot(fp, "vi-new", MB, 100)
    monkeypatch.setenv(cache_trim.MAX_MB_ENV, "2.5")
    cache_trim.trim_cache()
    assert _exists(old) == [False, False, False]
    assert not (fp / "vi-old").exists()
    assert all(_exists(new))


def test_a_database_in_use_is_never_trimmed(
    cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _file(cache / "projects" / "slug" / "index" / "fp" / "index.db", 3 * MB, 900)
    monkeypatch.setenv(cache_trim.MAX_MB_ENV, "1")
    cache_trim.trim_cache()
    assert db.exists()


def test_entry_larger_than_cap_goes_without_evicting_the_rest(
    cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pool = cache / "adhoc" / "render" / "fp"
    small = _render_entry(pool, "small", MB // 4, 300)
    huge = _render_entry(pool, "huge", 3 * MB, 1)
    monkeypatch.setenv(cache_trim.MAX_MB_ENV, "1")
    cache_trim.trim_cache()
    assert _exists(huge) == [False, False]
    assert all(_exists(small))


def test_oversize_render_is_returned_but_not_kept(
    tmp_path: Path, cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A render bigger than the cap still comes back to the caller; the slot is
    removed after the store."""
    vi = tmp_path / "Foo.vi"
    vi.write_bytes(b"vi-bytes")
    monkeypatch.setenv(cache_trim.MAX_MB_ENV, "1")
    body = "x" * (2 * MB)
    slot = output_cache.store_render(
        vi, "html", "html|auto", "0.0", body, roots=LibraryRoots()
    )
    assert not slot.exists()
    kept = output_cache.store_render(
        vi, "html", "html|auto", "0.0", "small", roots=LibraryRoots()
    )
    assert kept.read_text(encoding="utf-8") == "small"
