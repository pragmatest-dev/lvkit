"""Where the sample VI corpus is, and how a test reads one sample of it.

The corpus is local-only (gitignored, pulled by ``scripts/pull_samples.sh``). A
machine can hold only some of its samples, so a test that reads a sample that was
not pulled skips. A file missing from a sample that WAS pulled is a real failure.
"""

from __future__ import annotations

from pathlib import Path

import pytest

# Built from this file, never from the working directory, so a test finds the
# corpus from any folder.
SAMPLES_ROOT = Path(__file__).resolve().parent.parent / ".lvkit" / "cache" / "samples"


def missing_sample(path: Path | str) -> Path | None:
    """The corpus-relative path of ``path`` (a file or folder in the corpus, by
    either the corpus folder's own path or the folder a link to it leads to) when
    its SAMPLE was not pulled -- the sample's top-level folder is missing -- else
    ``None``. A missing file inside a sample that is present is not a missing
    sample: it is a real failure (a wrong path lvkit built, a renamed file)."""
    candidate = SAMPLES_ROOT / path
    if candidate.exists():
        return None
    for root in (SAMPLES_ROOT, SAMPLES_ROOT.resolve()):
        if candidate.is_relative_to(root):
            relative = candidate.relative_to(root)
            if relative.parts and not (root / relative.parts[0]).exists():
                return relative
            return None
    return None


def sample(relative: str | Path) -> Path:
    """``SAMPLES_ROOT / relative`` (``relative`` may already be a path in the
    corpus); the calling test is skipped when the sample that path is in was not
    pulled (``missing_sample``). A missing file inside a pulled sample is not
    skipped: the test reads it and fails. Call it where the file is read (inside
    a test or fixture): a skip at import time would skip the whole module. A
    module-level constant is ``SAMPLES_ROOT / relative``, which never skips."""
    path = SAMPLES_ROOT / relative
    missing = missing_sample(path)
    if missing is not None:
        pytest.skip(f"corpus sample missing: {missing.as_posix()}")
    return path
