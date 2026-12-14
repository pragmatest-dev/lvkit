"""Shared test fixtures for lvkit tests."""

from __future__ import annotations

import functools
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from lvkit import lv_detect
from lvkit.codegen.context import CodeGenContext
from lvkit.run_report import UnreadableVIError

from .clfn_generated import generated_vi  # noqa: F401  (a fixture)
from .fake_kernel32 import kernel32  # noqa: F401  (a fixture)
from .helpers import (
    make_ctx,
    make_graph_with_terminals,
)
from .samples import SAMPLES_ROOT, missing_sample
from .text_encoding_pin import pinned_text_encoding  # noqa: F401  (a fixture)
from .time_zone import time_zone  # noqa: F401  (a fixture)

# The sample VI corpus is local-only (gitignored, pulled via
# scripts/pull_samples.sh) — never committed and absent on a fresh clone or a CI
# runner that hasn't fetched it. Tests marked `needs_samples` read from it.
TEST_CACHE_ROOT = SAMPLES_ROOT.parent.parent / "test-cache"
_HAVE_SAMPLES = SAMPLES_ROOT.is_dir() and any(SAMPLES_ROOT.iterdir())


def pytest_collection_modifyitems(config, items):
    """Skip `needs_samples` tests when the sample corpus is absent, so a fresh
    clone reports skips rather than dozens of failures. CI runs
    ``-m "not needs_samples"`` (.github/workflows/ci.yml), so it never reads the
    corpus; locally the tests run against the pulled corpus. A corpus that is only
    partly pulled skips each test whose own sample is missing: see ``sample`` and
    ``pytest_runtest_makereport``."""
    if _HAVE_SAMPLES:
        return
    skip = pytest.mark.skip(reason="sample corpus absent — run scripts/pull_samples.sh")
    for item in items:
        if "needs_samples" in item.keywords:
            item.add_marker(skip)


def _missing_sample_in(error: BaseException | None) -> Path | None:
    """The corpus-relative path a failure says it could not find: the file of a
    ``FileNotFoundError`` or the path of an ``UnreadableVIError``, along the chain
    of causes."""
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        named = None
        if isinstance(error, FileNotFoundError):
            named = error.filename
        elif isinstance(error, UnreadableVIError):
            named = error.path
        if named is not None:
            missing = missing_sample(named)
            if missing is not None:
                return missing
        error = error.__cause__ or error.__context__
    return None


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """A corpus test that fails because a sample file is not in the corpus is
    skipped, so a partly pulled corpus reports skips for what it lacks."""
    outcome = yield
    report = outcome.get_result()
    if call.excinfo is None or not report.failed:
        return
    missing = _missing_sample_in(call.excinfo.value)
    if missing is None:
        return
    path, line, _ = item.location
    report.outcome = "skipped"
    report.longrepr = (
        path,
        line,
        f"Skipped: corpus sample missing: {missing.as_posix()}",
    )


@pytest.fixture(autouse=True)
def _sanitize_git_env(monkeypatch):
    """Strip git's repo-locating env vars so a test's ``git -C <sample repo>``
    subprocess resolves THAT repo, not whatever the ambient environment points at.

    Under the pre-commit hook the suite runs with ``GIT_DIR`` / ``GIT_WORK_TREE`` /
    ``GIT_INDEX_FILE`` (and friends) exported, pointing at the lvkit repo. A child
    ``git -C <other repo> show`` then INHERITS them, they take precedence over
    ``-C``, git looks the ref up in the wrong repo, and the call fails with exit
    128 (yielding an empty / unreadable VI). That flake appears ONLY under
    pre-commit — never in a bare ``pytest`` run — so it is invisible until commit
    time. Clearing these makes ``-C`` authoritative for every git-extracting test
    (test_diff, test_class_field_walkup, …) in one place."""
    for var in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_COMMON_DIR",
        "GIT_PREFIX",
    ):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture(scope="session", autouse=True)
def _one_process_per_pool():
    """lvkit's extraction pool and parallel parse each use one process in a test
    worker. pytest already runs its workers in parallel; at their own sizes
    (up to 8 extraction processes, one parse process per core) a measured run of
    the corpus tests peaked at 72 spawned processes using 5.2 GB beside the 4
    workers. A test that starts lvkit in a subprocess gets lvkit's own sizes."""
    from lvkit import extract_pool
    from lvkit.graph import loading

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(extract_pool, "_MAX_WORKERS", 1)
        patch.setattr(
            loading,
            "parallel_parse_directory",
            functools.partial(loading.parallel_parse_directory, max_workers=1),
        )
        yield


@pytest.fixture(scope="session")
def _corpus_cache_dir():
    """One cache for every test worker and every run, shared by the corpus
    tests, in ``<repo>/.lvkit/test-cache`` (gitignored with ``.lvkit/``).
    Extraction is keyed by each VI's content and by lvkit's extraction-code
    fingerprint (a level of the cache path), so a VI one test or one earlier run
    extracted is reused instead of re-running pylabview, and an entry from other
    code is never read. Concurrent writers are safe: each extraction is
    published by an atomic rename."""
    TEST_CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    return TEST_CACHE_ROOT


@pytest.fixture(autouse=True)
def _mcp_work_in_process(request):
    """MCP tool tests patch the code a tool runs (the graph loader, the LabVIEW
    search), which a worker process does not see, so their work runs in the test
    process. A test marked ``mcp_worker`` runs it in the real worker."""
    worker = sys.modules.get("lvkit.mcp.server.worker")
    if worker is None:
        yield
        return
    worker.set_in_process("mcp_worker" not in request.keywords)
    yield
    worker.set_in_process(False)
    worker.reopen()


@pytest.fixture(autouse=True)
def _no_host_labview(monkeypatch):
    """A test never depends on a LabVIEW installed on the host."""
    monkeypatch.setattr(lv_detect, "detect_labview", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _hermetic_cache(request, tmp_path_factory, monkeypatch):
    """Point the cache at a tmp dir so no test ever writes to the real
    ``~/.cache/lvkit`` (or a repo's ``.lvkit/cache``). A corpus test
    (``needs_samples``) uses the shared corpus cache (``_corpus_cache_dir``);
    every other test, and a corpus test marked ``cold_cache``, starts with an
    empty one. ``monkeypatch.setenv`` mutates ``os.environ`` in process, so
    subprocess-based CLI tests inherit ``LVKIT_CACHE_DIR`` too.

    A test without ``needs_samples`` that extracts a VI of the sample corpus in
    the test process fails. Every extraction there passes ``_artifact_slot``; a
    read in a subprocess, or of a corpus file without extracting it, is not
    checked."""
    node = request.node
    shared = node.get_closest_marker("needs_samples") and not node.get_closest_marker(
        "cold_cache"
    )
    cache_dir = (
        request.getfixturevalue("_corpus_cache_dir")
        if shared
        else tmp_path_factory.mktemp("lvkit-cache")
    )
    monkeypatch.setenv("LVKIT_CACHE_DIR", str(cache_dir))

    from lvkit import extractor, staging

    if not node.get_closest_marker("needs_samples"):
        real_slot = extractor._artifact_slot

        def checked_slot(vi_path, output_dir, roots):
            resolved = Path(vi_path).resolve()
            for root in (SAMPLES_ROOT, SAMPLES_ROOT.resolve()):
                if resolved.is_relative_to(root):
                    pytest.fail(
                        f"{node.nodeid} reads the sample corpus "
                        f"({resolved.relative_to(root).as_posix()}) but is not "
                        "marked needs_samples"
                    )
            return real_slot(vi_path, output_dir, roots)

        monkeypatch.setattr(extractor, "_artifact_slot", checked_slot)

    yield
    staging.release_all()


@pytest.fixture(autouse=True)
def _catalogs_keep_their_methods():
    """A test leaves no method stored on a shared catalog object (the vi.lib and
    primitive resolvers every test in a worker shares). ``monkeypatch.setattr`` on
    the object itself puts the bound method back when undone, as an attribute of
    the object: a later test's patch of the class is then never called, and that
    test fails only when it runs after this one in the same worker. Patch the
    class instead. The method is removed so the following tests are unaffected."""
    yield
    from lvkit import primitive_resolver, vilib_resolver

    for catalog in (primitive_resolver._resolver, vilib_resolver._resolver):
        if catalog is None:
            continue
        cls = type(catalog)
        stored = sorted(
            name for name in vars(catalog) if callable(getattr(cls, name, None))
        )
        for name in stored:
            delattr(catalog, name)
        if stored:
            pytest.fail(
                f"the test left {stored} stored on the shared {cls.__name__}: "
                "patch the class, not the shared object"
            )


@pytest.fixture
def graph_factory():
    """Fixture providing graph construction helpers."""
    return make_graph_with_terminals


@pytest.fixture
def ctx_with_terminals():
    """Fixture: create a CodeGenContext with a graph that has the given terminals.

    Usage: ctx = ctx_with_terminals("t1", "t2", "t3")
    """

    def _factory(*terminal_ids: str) -> CodeGenContext:
        return make_ctx(*terminal_ids)

    return _factory


# Two revisions of one VI from the JKI-VI-Tester sample (BSD-3-Clause): the diff
# tests compare the older one (``_DIFF_BASE_REF``) with the sample's current file.
_DIFF_REPO = SAMPLES_ROOT / "JKI-VI-Tester"
_DIFF_VI = "source/Classes/TestCase/run.vi"
_DIFF_BASE_REF = "92be264"


@dataclass(frozen=True)
class ViDiffPair:
    """``base`` -> ``head`` copies in a temporary folder; ``root`` holds both."""

    base: Path
    head: Path
    root: Path


@pytest.fixture(scope="session")
def vi_diff_pair(tmp_path_factory: pytest.TempPathFactory) -> ViDiffPair:
    """An older and the current revision of ``TestCase/run.vi``, copied into a
    temporary folder, so a diff test reads nothing from (and writes nothing to)
    the repository."""
    head_src = _DIFF_REPO / _DIFF_VI
    if not head_src.is_file():
        pytest.skip(f"{head_src} not present on this machine")
    shown = subprocess.run(
        ["git", "-C", str(_DIFF_REPO), "show", f"{_DIFF_BASE_REF}:{_DIFF_VI}"],
        capture_output=True,
    )
    if shown.returncode != 0:
        pytest.skip(f"{_DIFF_REPO} has no revision {_DIFF_BASE_REF}")
    root = tmp_path_factory.mktemp("vi_diff_pair")
    base = root / "run_base.vi"
    base.write_bytes(shown.stdout)
    head = root / "run_head.vi"
    shutil.copyfile(head_src, head)
    return ViDiffPair(base=base, head=head, root=root)
