"""Unit tests for the cache-path logic (task #78; moved to ``cache_paths``).

Drives ``cache_paths.classify(vi, "extract")`` / ``extractor._cache_target``
directly for every row of the design doc's classification matrix, plus the
cache-freshness (mtime fast-path vs content-hash) invalidation logic. The autouse
``_hermetic_cache`` fixture (conftest) points ``LVKIT_CACHE_DIR`` at a per-test
tmp dir, so the global cache root here is always that tmp dir and nothing touches
the real ``~/.lvkit/cache``.

The location primitives now live in the stdlib-only ``lvkit.cache_paths`` module
(so the CLI's cache-HIT path can import them without pulling pylabview); the
layout is PROJECT-FIRST — a source's identity is named once and the artifact KIND
hangs off it, so an extraction lands under ``<cache>/<ns>/<slug>/extract/…``.

The crux regression: a vendored OpenG VI that lives *inside* a project tree but
is NOT under the run's ``userlib_root`` must land under ``projects/…`` — the
prefix-match answer — not the ``shared/…`` tier the old substring scan gave.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from lvkit import cache_paths, extractor
from lvkit.cache_paths import LibraryRoots
from lvkit.index import store as index_store
from lvkit.index.model import VIFacts
from lvkit.text_encoding import vers_language_of
from tests.samples import SAMPLES_ROOT

_SAMPLE_VI = SAMPLES_ROOT.joinpath(
    "LabVIEW-DAQ/Fiber Photometry/TrackDroppedFrames_FP.vi"
)


def _touch_vi(path: Path) -> Path:
    """Create an empty ``.vi`` file (+ parents). The classifier only does path
    arithmetic + ancestor marker checks, so contents are irrelevant here."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def _mark_project(root: Path) -> None:
    """Make ``root`` a project root (git marker) so ``_project_root_for`` finds
    it."""
    (root / ".git").mkdir(parents=True, exist_ok=True)


def _cache() -> Path:
    """The per-test cache root (``LVKIT_CACHE_DIR``). Project-first, so a slug's
    artifacts live at ``<cache>/<ns>/<slug>/<kind>/…``."""
    return cache_paths.global_cache_root()


# ── classification matrix ──────────────────────────────────────────────────


class TestClassify:
    def test_no_project_is_adhoc(self, tmp_path: Path) -> None:
        # A bare dir with no .git/.lvkit ancestor -> adhoc has NO owner slug, so
        # the kind sits right under the namespace: adhoc/extract/<fp>/<vi slot>.
        vi = _touch_vi(tmp_path / "loose" / "foo.vi")
        target, source, ns = cache_paths.classify(vi, "extract", LibraryRoots())
        slot = cache_paths._vi_slot(vi.resolve())
        xfp = cache_paths.kind_fingerprint("extract")
        assert target == _cache() / "adhoc" / "extract" / xfp / slot
        assert source == "foo.vi"
        assert ns == "adhoc"

    def test_adhoc_siblings_get_their_own_slot(self, tmp_path: Path) -> None:
        a = _touch_vi(tmp_path / "loose" / "a.vi")
        b = _touch_vi(tmp_path / "loose" / "b.vi")
        da, _, _ = cache_paths.classify(a, "extract", LibraryRoots())
        db, _, _ = cache_paths.classify(b, "extract", LibraryRoots())
        assert da != db
        assert da == cache_paths.classify(a, "extract", LibraryRoots())[0]

    def test_under_project_is_projects(self, tmp_path: Path) -> None:
        proj = tmp_path / "myproj"
        _mark_project(proj)
        vi = _touch_vi(proj / "src" / "bar.vi")
        target, source, ns = cache_paths.classify(vi, "extract", LibraryRoots())
        slug = cache_paths._slug(proj.resolve())
        xfp = cache_paths.kind_fingerprint("extract")
        rel = Path("src") / "bar.vi"
        vslot = cache_paths._vi_slot(rel)
        # Bounded per-VI slot (vi-<hash of the owner-relative path>), NOT the
        # reproduced ``src/`` hierarchy — so tree depth can't overflow the path.
        assert target == _cache() / "projects" / slug / "extract" / xfp / vslot
        # source_label still carries the REAL owner-relative path for meta.json.
        assert source == str(rel)
        assert ns == "projects"

    def test_under_vilib_root_is_shared_vilib(self, tmp_path: Path) -> None:
        vilib = tmp_path / "LV2025-64" / "vi.lib"
        vi = _touch_vi(vilib / "Utility" / "u.vi")
        roots = LibraryRoots.of(vilib_root=vilib)
        target, source, ns = cache_paths.classify(vi, "extract", roots)
        slug = cache_paths._slug(vilib.resolve())
        xfp = cache_paths.kind_fingerprint("extract")
        rel = Path("Utility") / "u.vi"
        vslot = cache_paths._vi_slot(rel)
        assert (
            target == _cache() / "shared" / "vilib" / slug / "extract" / xfp / vslot
        )
        assert source == str(rel)
        assert ns == "shared"

    def test_under_userlib_root_is_shared_userlib(self, tmp_path: Path) -> None:
        userlib = tmp_path / "install" / "user.lib"
        vi = _touch_vi(userlib / "MyAddon" / "a.vi")
        roots = LibraryRoots.of(userlib_root=userlib)
        target, _, _ = cache_paths.classify(vi, "extract", roots)
        slug = cache_paths._slug(userlib.resolve())
        xfp = cache_paths.kind_fingerprint("extract")
        rel = Path("MyAddon") / "a.vi"
        vslot = cache_paths._vi_slot(rel)
        assert (
            target == _cache() / "shared" / "userlib" / slug / "extract" / xfp / vslot
        )

    def test_vendored_openg_under_project_is_projects_not_shared(
        self, tmp_path: Path
    ) -> None:
        """THE crux: OpenG vendored inside the project tree, with the run's
        userlib_root pointing at a *different* install dir. Prefix-match must put
        it under projects/ (a project copy), never shared/ — which the old
        substring `_OpenG.lib` marker got wrong."""
        proj = tmp_path / "work"
        _mark_project(proj)
        vi = _touch_vi(proj / "user.lib" / "_OpenG.lib" / "array" / "Sort.vi")
        # A real, unrelated install userlib elsewhere — the VI is NOT under it.
        other_userlib = tmp_path / "LVinstall" / "user.lib"
        other_userlib.mkdir(parents=True, exist_ok=True)
        roots = LibraryRoots.of(userlib_root=other_userlib)

        target, _, _ = cache_paths.classify(vi, "extract", roots)
        assert (_cache() / "projects") in target.parents
        assert (_cache() / "shared") not in target.parents

    def test_two_vilib_roots_distinct_namespaces(self, tmp_path: Path) -> None:
        """LV2025-64 vs -32: two distinct vilib roots -> distinct shared/vilib
        namespaces, no collision, even for the same relative VI path."""
        root64 = tmp_path / "LV2025-64" / "vi.lib"
        root32 = tmp_path / "LV2025-32" / "vi.lib"
        rel = Path("Utility") / "same.vi"
        vi64 = _touch_vi(root64 / rel)
        vi32 = _touch_vi(root32 / rel)

        t64, _, _ = cache_paths.classify(
            vi64, "extract", LibraryRoots.of(vilib_root=root64)
        )
        t32, _, _ = cache_paths.classify(
            vi32, "extract", LibraryRoots.of(vilib_root=root32)
        )

        assert t64 != t32
        # target == shared/vilib/<slug>/extract/<fp>/Utility -> the <slug> is
        # parent.parent.parent, and parent.parent.parent.parent is the
        # shared/vilib tier.
        shared_vilib = _cache() / "shared" / "vilib"
        assert shared_vilib in t64.parents and shared_vilib in t32.parents
        assert t64.parent.parent.parent.parent == t32.parent.parent.parent.parent
        assert t64.parent.parent.parent.name != t32.parent.parent.parent.name

    def test_shared_vilib_reused_across_projects(self, tmp_path: Path) -> None:
        """A vilib VI resolves to the SAME shared entry regardless of which
        project is being processed — written once, reused by both."""
        vilib = tmp_path / "LV" / "vi.lib"
        vi = _touch_vi(vilib / "Array" / "Init.vi")
        roots = LibraryRoots.of(vilib_root=vilib)

        first, _, _ = cache_paths.classify(vi, "extract", roots)
        # (a second project's pass with the same library folders sees the same VI)
        second, _, _ = cache_paths.classify(vi, "extract", roots)
        assert first == second
        assert (_cache() / "shared" / "vilib") in first.parents

    def test_cache_target_is_the_classified_slot_and_is_not_created(
        self, tmp_path: Path
    ) -> None:
        # The slot appears only when a finished extraction is published into it.
        proj = tmp_path / "p"
        _mark_project(proj)
        vi = _touch_vi(proj / "x.vi")
        target = extractor._cache_target(vi, LibraryRoots())
        assert target == cache_paths.classify(vi, "extract", LibraryRoots())[0]
        assert not target.exists()


# ── the per-kind <fp> path level + the compact slug ─────────────────────────


class TestFingerprintPathLevel:
    def test_kind_fingerprint_mapping(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """extract keys off extraction_fingerprint; render/diff/index off
        source_fingerprint — both truncated to 8 hex."""
        monkeypatch.setattr(cache_paths, "source_fingerprint", lambda: "S" * 40)
        monkeypatch.setattr(cache_paths, "extraction_fingerprint", lambda: "E" * 40)
        assert cache_paths.kind_fingerprint("extract") == "E" * 8
        for kind in ("render", "diff", "index"):
            assert cache_paths.kind_fingerprint(kind) == "S" * 8

    def test_render_change_does_not_move_extract_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The crux of putting <fp> BELOW <kind>: a render/parser edit bumps
        source_fingerprint (re-namespacing render) but leaves extraction_fingerprint
        alone — so the extract path is stable and extraction is NOT redone."""
        proj = tmp_path / "p"
        _mark_project(proj)
        vi = _touch_vi(proj / "x.vi")
        monkeypatch.setattr(cache_paths, "extraction_fingerprint", lambda: "extAAAAA")
        monkeypatch.setattr(cache_paths, "source_fingerprint", lambda: "srcAAAAA")
        ext1, _, _ = cache_paths.classify(vi, "extract", LibraryRoots())
        ren1, _, _ = cache_paths.classify(vi, "render", LibraryRoots())
        # Edit render/parser code only: source fp changes, extraction fp stable.
        monkeypatch.setattr(cache_paths, "source_fingerprint", lambda: "srcBBBBB")
        ext2, _, _ = cache_paths.classify(vi, "extract", LibraryRoots())
        ren2, _, _ = cache_paths.classify(vi, "render", LibraryRoots())
        assert ext1 == ext2  # extraction slot unaffected -> no re-extract
        assert ren1 != ren2  # render slot re-namespaced -> rebuilds

    def test_slug_is_tail_hash_bounded_and_unique(self) -> None:
        """The slug is <tail>-<8hex-of-full-path>: readable tail, path-unique hash,
        always bounded. Two different paths sharing a tail must NOT collide."""
        a = Path("/home/u/projects/acme/test")
        b = Path("/home/u/other/test")  # SAME tail, different path
        sa, sb = cache_paths._slug(a), cache_paths._slug(b)
        assert sa.startswith("test-") and sb.startswith("test-")
        assert sa != sb  # tail collision disambiguated by the path hash
        assert cache_paths._slug(a) == sa  # deterministic
        assert len(sa) == len("test-") + 8  # bounded regardless of path depth


# ── one-time cleanup of the abandoned kind-first cache ──────────────────────


class TestLegacyCleanup:
    """The layout check runs once per root, at the first use of the root."""

    @staticmethod
    def _fresh_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        root = tmp_path / "cache-root"
        monkeypatch.setenv("LVKIT_CACHE_DIR", str(root))
        return root

    @staticmethod
    def _marker(root: Path) -> str:
        return (root / "_layout_version").read_text(encoding="utf-8").strip()

    def test_kind_first_trees_deleted(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The abandoned kind-first trees (``<root>/{extract,render,diff,index}/
        ...``) are deleted at first use (slugs live BELOW ``projects``/``shared``/
        ``adhoc``, so the kind names are never top-level under project-first)."""
        root = self._fresh_root(tmp_path, monkeypatch)
        for kind in ("extract", "render", "diff", "index"):
            d = root / kind / "projects" / "myslug"
            d.mkdir(parents=True)
            (d / "stale").write_text("old", encoding="utf-8")

        assert cache_paths.global_cache_root() == root

        for kind in ("extract", "render", "diff", "index"):
            assert not (root / kind).exists()
        assert self._marker(root) == cache_paths._LAYOUT_VERSION

    def test_old_marker_drops_derived_namespaces_once(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A marker of another version drops ``projects``/``shared``/``adhoc`` at
        first use and stamps the current version; a current-version entry then
        survives."""
        root = self._fresh_root(tmp_path, monkeypatch)
        root.mkdir()
        (root / "_layout_version").write_text("2", encoding="utf-8")
        stale = root / "projects" / "myslug" / "extract" / "keep"
        stale.parent.mkdir(parents=True)
        stale.write_text("old", encoding="utf-8")

        cache_paths.global_cache_root()

        assert not stale.exists()
        assert self._marker(root) == cache_paths._LAYOUT_VERSION
        live = root / "projects" / "p-abcd1234" / "extract" / "ef012345" / "x"
        live.parent.mkdir(parents=True)
        live.write_text("new", encoding="utf-8")
        cache_paths.global_cache_root()  # already checked -> no wipe
        assert live.read_text(encoding="utf-8") == "new"

    def test_current_marker_deletes_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        root = self._fresh_root(tmp_path, monkeypatch)
        root.mkdir()
        (root / "_layout_version").write_text(
            cache_paths._LAYOUT_VERSION, encoding="utf-8"
        )
        keep = root / "projects" / "myslug" / "extract" / "keep"
        keep.parent.mkdir(parents=True)
        keep.write_text("live", encoding="utf-8")

        cache_paths.global_cache_root()

        assert keep.read_text(encoding="utf-8") == "live"

    def test_content_without_marker_is_cleaned(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A cache from before the marker existed (folders, no marker) is cleaned
        and stamped."""
        root = self._fresh_root(tmp_path, monkeypatch)
        stale = root / "projects" / "myslug" / "extract" / "keep"
        stale.parent.mkdir(parents=True)
        stale.write_text("old", encoding="utf-8")

        cache_paths.global_cache_root()

        assert not stale.exists()
        assert self._marker(root) == cache_paths._LAYOUT_VERSION

    def test_fresh_cache_keeps_an_index_saved_before_any_extraction(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A new cache deletes nothing: an index saved first survives the first
        extraction-path call."""
        root = self._fresh_root(tmp_path, monkeypatch)
        project = tmp_path / "proj"
        project.mkdir()
        index_store.save(
            project,
            [VIFacts(path=str(project / "a.vi"), name="a.vi", content_sha="a")],
        )
        db = index_store._db_file(project)
        assert db.exists()

        extractor._cache_target(project / "a.vi", LibraryRoots())

        assert db.exists()
        assert root in db.parents
        assert self._marker(root) == cache_paths._LAYOUT_VERSION

    def test_concurrent_first_use_never_deletes_a_directory_being_created(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Every cache kind gets the root from ``global_cache_root`` before
        creating its directory. On a fresh root, concurrent callers must not
        delete the namespaces while another is creating a directory under them (a
        ``mkdir(parents=True)`` that raced the deletion raised
        FileNotFoundError)."""
        for round_ in range(300):
            root = tmp_path / f"root{round_}"
            monkeypatch.setenv("LVKIT_CACHE_DIR", str(root))

            def first_use(i: int, root: Path = root) -> None:
                cache_paths.global_cache_root()
                (root / "projects" / f"p{i}" / "extract" / "x").mkdir(
                    parents=True, exist_ok=True
                )

            with ThreadPoolExecutor(max_workers=12) as ex:
                list(ex.map(first_use, range(12)))  # re-raises any worker error


# ── cache freshness: mtime fast-path vs content-hash invalidation ───────────


class TestCacheFreshness:
    def test_text_encoding_change_invalidates(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        vi = tmp_path / "x.vi"
        vi.write_bytes(b"same bytes")
        meta = tmp_path / "x.meta.json"
        monkeypatch.setattr(extractor, "labview_text_encoding", lambda: "gbk")
        extractor._write_cache_meta(vi, meta, LibraryRoots())

        assert cache_paths.meta_fresh(
            vi,
            meta,
            extra={"text_encoding": "gbk"},
        )
        assert not cache_paths.meta_fresh(
            vi,
            meta,
            extra={"text_encoding": "cp1252"},
        )

    def test_touch_hits_fastpath_content_edit_invalidates(self, tmp_path: Path) -> None:
        f = tmp_path / "x.vi"
        f.write_bytes(b"hello world")
        meta = tmp_path / "x.meta.json"
        extractor._write_cache_meta(f, meta, LibraryRoots())

        # Unchanged -> fresh.
        assert cache_paths.meta_fresh(f, meta)

        # Touch only (mtime bumped, same bytes) -> fresh via sha fast-path.
        st = f.stat()
        os.utime(f, (st.st_atime, st.st_mtime + 100))
        assert cache_paths.meta_fresh(f, meta)

        # Content edit -> not fresh, re-extract.
        f.write_bytes(b"hello world!!")
        assert not cache_paths.meta_fresh(f, meta)

    def test_extra_fields_must_match(self, tmp_path: Path) -> None:
        """When ``extra`` is given (e.g. lvkit version + render options), a
        mismatch is a miss even though the VI bytes are unchanged — the hook the
        render/diff output cache uses to invalidate on a version/options change.
        """
        f = tmp_path / "x.vi"
        f.write_bytes(b"same bytes")
        meta = tmp_path / "x.meta.json"
        cache_paths.write_meta(f, meta, lvkit_version="0.5.7", options="html|auto")

        assert cache_paths.meta_fresh(
            f, meta, extra={"lvkit_version": "0.5.7", "options": "html|auto"}
        )
        # Version bump -> miss.
        assert not cache_paths.meta_fresh(
            f, meta, extra={"lvkit_version": "0.5.8", "options": "html|auto"}
        )
        # Options change (e.g. theme) -> miss.
        assert not cache_paths.meta_fresh(
            f, meta, extra={"lvkit_version": "0.5.7", "options": "svg|dark"}
        )


# ── real extraction: cold miss extracts, warm hit does not ──────────────────


# These tests check index or cache state, so each starts with an
# empty cache instead of the one corpus tests share.
pytestmark = pytest.mark.cold_cache


@pytest.mark.needs_samples
class TestRealExtraction:
    SAMPLE = SAMPLES_ROOT.joinpath(
        "LabVIEW-DAQ/Fiber Photometry/TrackDroppedFrames_FP.vi"
    )

    def test_cold_extracts_warm_hits_edit_reextracts(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        if not self.SAMPLE.exists():
            pytest.skip(f"sample VI not available: {self.SAMPLE}")
        # Copy into a temp dir so we can mutate it without touching the corpus.
        vi = tmp_path / "sample.vi"
        vi.write_bytes(self.SAMPLE.read_bytes())

        calls: list[int] = []
        orig = extractor._extract_in_process

        def spy(vi: Path, out: Path, stem: str) -> None:
            calls.append(1)
            return orig(vi, out, stem)

        monkeypatch.setattr(extractor, "_extract_in_process", spy)

        # Cold -> one extraction, cache lands under LVKIT_CACHE_DIR.
        bd, _fp, _main = extractor.extract_vi_xml(vi, roots=LibraryRoots())
        assert len(calls) == 1
        assert cache_paths.global_cache_root() in bd.resolve().parents

        # Warm -> hit, no new extraction.
        extractor.extract_vi_xml(vi, roots=LibraryRoots())
        assert len(calls) == 1

        # Touch only -> still a hit (sha fast-path).
        st = vi.stat()
        os.utime(vi, (st.st_atime, st.st_mtime + 100))
        extractor.extract_vi_xml(vi, roots=LibraryRoots())
        assert len(calls) == 1

        # Content edit -> re-extract (restore-then-append keeps it a valid VI).
        data = self.SAMPLE.read_bytes()
        vi.write_bytes(data + b"\x00")
        extractor.extract_vi_xml(vi, roots=LibraryRoots())
        assert len(calls) == 2


# ── repo-cleanliness invariant + cold/warm parity (subprocess CLI) ──────────


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    """Run `lvkit` in a subprocess. LVKIT_CACHE_DIR is set in os.environ by the
    autouse hermetic-cache fixture, so the child inherits it."""
    return subprocess.run(
        [sys.executable, "-m", "lvkit.cli", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


@pytest.mark.needs_samples
class TestRepoCleanliness:
    def test_describe_never_writes_lvkit_cache_into_repo(self, tmp_path: Path) -> None:
        if not _SAMPLE_VI.exists():
            pytest.skip(f"sample VI not available: {_SAMPLE_VI}")
        # A throwaway git repo with the VI copied inside it.
        repo = tmp_path / "userrepo"
        (repo / ".git").mkdir(parents=True)
        vi = repo / "MyVI.vi"
        vi.write_bytes(_SAMPLE_VI.read_bytes())

        res = _run_cli("describe", str(vi))
        assert res.returncode == 0, res.stderr

        # The whole point: no derived cache appears in the user's repo.
        assert not (repo / ".lvkit" / "cache").exists()
        assert not (repo / ".lvkit").exists()

        # And the extraction landed under LVKIT_CACHE_DIR (projects/<slug>/extract).
        # The managed cache names the artifact ``vi_BDHb.xml`` (a bounded fixed
        # name), under a per-VI ``vi-<hash>`` slot; the real source name lives in
        # the meta sidecar, not the filename.
        cache_root = Path(os.environ["LVKIT_CACHE_DIR"])
        bd_files = list(cache_root.rglob("vi_BDHb.xml"))
        assert bd_files, f"no extraction found under {cache_root}"
        parents = bd_files[0].parents
        assert bd_files[0].parent.name.startswith("vi-")
        assert (cache_root / "projects") in parents
        assert "extract" in {p.name for p in parents}
        meta = json.loads(
            (bd_files[0].parent / "vi.meta.json").read_text(encoding="utf-8")
        )
        assert meta["source"].endswith("MyVI.vi")

    def test_cold_and_warm_runs_are_byte_identical(self, tmp_path: Path) -> None:
        if not _SAMPLE_VI.exists():
            pytest.skip(f"sample VI not available: {_SAMPLE_VI}")
        repo = tmp_path / "r"
        (repo / ".git").mkdir(parents=True)
        vi = repo / "V.vi"
        vi.write_bytes(_SAMPLE_VI.read_bytes())

        cold = _run_cli("describe", str(vi))
        warm = _run_cli("describe", str(vi))
        assert cold.returncode == 0 and warm.returncode == 0, cold.stderr
        assert cold.stdout == warm.stdout


class TestGlobalHomeGuard:
    """`find_project_store` must never mistake the branded global home
    (`~/.lvkit`) for a *project* store — any `.lvkit/` dir otherwise qualifies.
    The guard compares against the `global_home()` accessor, so we drive the
    accessor here rather than a hard-coded path."""

    def test_home_lvkit_is_not_a_project_store(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from lvkit import project_store

        home_store = tmp_path / ".lvkit"  # stands in for ~/.lvkit
        home_store.mkdir()
        monkeypatch.setattr(project_store, "global_home", lambda: home_store)

        # A VI sitting loose under the home, no nearer .git/.lvkit.
        loose = tmp_path / "loose"
        loose.mkdir()
        assert project_store.find_project_store(loose) != home_store

    def test_real_project_store_still_found(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from lvkit import project_store

        monkeypatch.setattr(project_store, "global_home", lambda: tmp_path / ".lvkit")
        proj = tmp_path / "proj"
        (proj / ".lvkit").mkdir(parents=True)
        assert project_store.find_project_store(proj) == proj / ".lvkit"

    def test_project_root_skips_global_home_lvkit(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The classifier's own root walk (`cache_paths._project_root_for`) must
        also skip `~/.lvkit`. Without the guard, a VI inside a git repo that
        lives under $HOME resolves to hash($HOME) — every project collapsing
        into one bucket and climbing past its own `.git`. Regression for the
        observed Windows cache tree (#78)."""
        from lvkit import project_store

        # A temp dir that already sits under a real `.lvkit` (the machine's own
        # ~/.lvkit, as on Windows where %TEMP% is under the user profile) makes
        # that store the global home for this scenario; otherwise stand one up.
        outer_stores = [
            a / ".lvkit" for a in tmp_path.parents if (a / ".lvkit").is_dir()
        ]
        if len(outer_stores) > 1:
            pytest.skip("temp dir sits under more than one .lvkit store")
        if outer_stores:
            home, global_store = tmp_path, outer_stores[0]
        else:
            home = tmp_path / "home"
            global_store = home / ".lvkit"
            global_store.mkdir(parents=True)
        monkeypatch.setattr(project_store, "global_home", lambda: global_store)

        repo = home / "repo"  # a real git repo nested under the home
        (repo / ".git").mkdir(parents=True)
        vi = _touch_vi(repo / "source" / "x.vi")

        # Resolves to the repo, not the home; and lands under slug(repo).
        assert cache_paths._project_root_for(vi.resolve()) == repo.resolve()
        target, source, _ = cache_paths.classify(vi, "extract", LibraryRoots())
        slug = cache_paths._slug(repo.resolve())
        xfp = cache_paths.kind_fingerprint("extract")
        rel = Path("source") / "x.vi"
        vslot = cache_paths._vi_slot(rel)
        assert target == _cache() / "projects" / slug / "extract" / xfp / vslot
        assert source == str(rel)


def test_fingerprints_prefer_embedded_build_values(monkeypatch):
    """A FROZEN (PyInstaller) build ships compiled code, not ``.py`` sources, so
    the fingerprints can't be computed live there — ``source_fingerprint`` would
    see only the bundled data files (blind to code) and ``extraction_fingerprint``
    would have no sources to read. The build embeds both, and each function must
    return the embedded value so the binary's caches stay correct and code-aware.
    """
    monkeypatch.setattr(
        cache_paths,
        "_embedded_fingerprints",
        lambda: {"source": "SRC_EMBEDDED", "extraction": "EXT_EMBEDDED"},
    )
    cache_paths.source_fingerprint.cache_clear()
    cache_paths.extraction_fingerprint.cache_clear()
    assert cache_paths.source_fingerprint() == "SRC_EMBEDDED"
    assert cache_paths.extraction_fingerprint() == "EXT_EMBEDDED"
    cache_paths.source_fingerprint.cache_clear()
    cache_paths.extraction_fingerprint.cache_clear()


def test_extraction_fingerprint_frozen_fallback_without_embed(monkeypatch):
    """Last-resort defense: a frozen build with neither ``.py`` sources NOR an
    embedded fingerprint must NOT crash reading its own source — it falls back to
    the immutable release version.

    Regression: the desktop binary read ``_pylabview_patches.py`` at render time
    and raised ``FileNotFoundError`` from every extraction, so the render exited 0
    having written nothing and the extension failed with ENOENT on the missing
    ``preview.html``.
    """
    # Sources present (this test env), no embed: a real content hash.
    monkeypatch.setattr(cache_paths, "_embedded_fingerprints", dict)
    cache_paths.extraction_fingerprint.cache_clear()
    normal = cache_paths.extraction_fingerprint()
    assert len(normal) == 64 and all(c in "0123456789abcdef" for c in normal)

    # Now also deny reading the sources → the sentinel fallback, not a crash.
    real_read = Path.read_bytes

    def deny(self):
        if self.name in cache_paths._EXTRACTION_CODE_FILES:
            raise FileNotFoundError(self)
        return real_read(self)

    monkeypatch.setattr(Path, "read_bytes", deny)
    cache_paths.extraction_fingerprint.cache_clear()
    frozen = cache_paths.extraction_fingerprint()
    assert frozen == "extraction-unavailable"
    assert frozen != normal
    cache_paths.extraction_fingerprint.cache_clear()


def test_vers_language_from_root_reads_the_real_element():
    """A real corpus VI's degree sign was corrupted because nothing read the
    VI's own recorded 'vers' Language -- confirm the extraction path's own
    lookup finds it at its real, verified location (vers/Section/Version)."""
    import xml.etree.ElementTree as ET

    root = ET.fromstring(
        '<RSRC><vers><Section><Version Major="25" Minor="3" Language="33"/>'
        "</Section></vers></RSRC>"
    )
    assert vers_language_of(root) == 33


def test_vers_language_from_root_absent_or_non_numeric_is_none():
    import xml.etree.ElementTree as ET

    assert vers_language_of(ET.fromstring("<RSRC/>")) is None
    root = ET.fromstring(
        '<RSRC><vers><Section><Version Language="bogus"/></Section></vers></RSRC>'
    )
    assert vers_language_of(root) is None
