"""The SHA-256 of a direct dependency's file, for ``describe --dependency-hashes``."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from lvkit.cache_paths import sha256_file
from lvkit.run_report import Problem, ProblemKind, ProblemStage

from ..llb_members import vi_bytes_file

if TYPE_CHECKING:
    from .core import InMemoryVIGraph


def dependency_sha256(graph: InMemoryVIGraph, key: str, path: Path) -> str | None:
    """The digest of the dependency's file (an ``.llb`` member: the member's
    bytes). A file that cannot be read is one problem on that dependency and
    has no digest."""
    try:
        return sha256_file(vi_bytes_file(path))
    except OSError as exc:
        reason = "could not be read to compute its SHA-256"
        if exc.strerror:
            reason += f" ({exc.strerror})"
        graph.record_problem(
            key,
            Problem(
                graph.key_label(key),
                ProblemStage.DESCRIBE,
                ProblemKind.UNREADABLE,
                reason,
            ),
            node_type=graph.node_type(key),
        )
        return None
