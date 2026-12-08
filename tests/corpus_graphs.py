"""Corpus VIs loaded once per test worker and shared by every test that reads
them.

Loading a large corpus VI with its subVIs takes tens of seconds, and many tests
read the same one. ``load_corpus_vi`` returns the same graph to each caller, so
callers treat it as read-only: a test that changes a graph loads its own with
``load_vi_by_path``. Tests of one large VI share an ``xdist_group`` mark so they
run on the worker that already holds its graph.

A worker keeps the last ``_GRAPHS_KEPT`` graphs, not every graph it loaded. A
measured run of the corpus tests made 313 calls for 283 different graphs: the
last 8 graphs keep 27 of the 30 repeat calls, while keeping every graph held
49-86 graphs per worker (1.4-2.1 GB each).
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

import pytest

from lvkit.graph import InMemoryVIGraph, load_vi_by_path
from lvkit.index.build import BuildResult, build_index
from lvkit.index.project import resolve_project
from lvkit.load_mode import LoadMode

from .samples import SAMPLES_ROOT, missing_sample

# The sample corpus's user.lib: the OpenG libraries the samples call through
# their recorded ``<userlib>/_OpenG.lib/...`` paths.
OPENG_USERLIB = SAMPLES_ROOT / "OpenG" / "extracted" / "File Group 0" / "user.lib"

_GRAPHS_KEPT = 8


@functools.lru_cache(maxsize=_GRAPHS_KEPT)
def load_corpus_vi(vi_path: Path) -> tuple[InMemoryVIGraph, str]:
    """``(graph, vi key)`` for ``vi_path`` loaded without layout, with the
    corpus's user.lib (``OPENG_USERLIB``) as the ``<userlib>`` root. The key is
    the one ``load_vi`` gave ``vi_path``. The graph is shared: do not change
    it. The calling test is skipped when ``vi_path`` is a sample the corpus
    lacks."""
    missing = missing_sample(vi_path)
    if missing is not None:
        pytest.skip(f"corpus sample missing: {missing.as_posix()}")
    return load_vi_by_path(
        vi_path, LoadMode.MINIMAL, userlib_root=OPENG_USERLIB, layout=False
    )


@functools.cache
def build_corpus_index(project_root: Path) -> BuildResult:
    """The index of every VI under ``project_root``, built once per test worker
    and shared by the tests that read it: do not change it. The build runs
    against the environment's own extraction cache (``LVKIT_CACHE_DIR`` is
    unset for it), so a cold cache still pays a full cold build."""
    saved = os.environ.pop("LVKIT_CACHE_DIR", None)
    try:
        root, vi_paths = resolve_project(project_root)
        return build_index(root, vi_paths)
    finally:
        if saved is not None:
            os.environ["LVKIT_CACHE_DIR"] = saved
