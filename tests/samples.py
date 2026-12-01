"""Where the sample VI corpus is, and how a test reads one sample of it.

The corpus is local-only (gitignored, pulled by ``scripts/pull_samples.sh``). A
machine can hold only part of it, so a test that reads a sample skips when that
sample is missing and never fails for it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

# Built from this file, never from the working directory, so a test finds the
# corpus from any folder.
SAMPLES_ROOT = Path(__file__).resolve().parent.parent / ".lvkit" / "cache" / "samples"


def missing_sample(path: Path | str) -> Path | None:
    """The corpus-relative path of ``path`` (a file or folder) when it lies in the
    corpus, by either the corpus folder's own path or the folder a link to it
    leads to, and does not exist there, else ``None``."""
    candidate = SAMPLES_ROOT / path
    if candidate.exists():
        return None
    for root in (SAMPLES_ROOT, SAMPLES_ROOT.resolve()):
        if candidate.is_relative_to(root):
            return candidate.relative_to(root)
    return None


def sample(relative: str | Path) -> Path:
    """``SAMPLES_ROOT / relative`` (``relative`` may already be a path in the
    corpus); the calling test is skipped when that path does not exist. Call it
    where the file is read (inside a test or fixture): a skip at import time
    would skip the whole module. A module-level constant is
    ``SAMPLES_ROOT / relative``, which never skips."""
    path = SAMPLES_ROOT / relative
    if not path.exists():
        inside = path.is_relative_to(SAMPLES_ROOT)
        shown = path.relative_to(SAMPLES_ROOT) if inside else path
        pytest.skip(f"corpus sample missing: {shown.as_posix()}")
    return path
