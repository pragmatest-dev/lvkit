"""Fingerprint the files a VI's saved references actually resolved to."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, TypedDict

from lvkit.cache_paths import sha256_file
from lvkit.llb_origin import vi_file_path
from lvkit.run_report import Problem, ProblemKind, ProblemStage

from .dependency_path import dependency_path
from .llb_members import vi_bytes_file

if TYPE_CHECKING:
    from .core import InMemoryVIGraph


class DependencyStatus(StrEnum):
    RESOLVED = "resolved"
    MISSING = "missing"
    UNRESOLVED = "unresolved"
    UNREADABLE = "unreadable"


@dataclass(frozen=True)
class DependencyProvenance:
    recorded_path: str | None
    resolved_path: str | None
    dependency: str
    sha256: str | None
    found_elsewhere: str | None
    status: DependencyStatus
    reason: str | None = None


class DependencyReport(TypedDict):
    walked: bool
    files: list[dict[str, str | None]]


def dependency_provenance(graph: InMemoryVIGraph, vi: str) -> DependencyReport:
    """Direct dependency files for this VI, using the existing resolution graph.

    The logical path of an LLB member is its archive plus member name. Its
    digest is the member's bytes. No result depends on the extraction path.
    """
    entries = []
    for key in graph.get_vi_dependencies(vi):
        saved = dependency_path(graph, key, vi)
        path = graph._dependency_file_path(key)
        # Labels have the same qualification and path rules as the other views.
        label = graph.key_label(key)
        if saved.missing:
            load_error = next(
                (
                    p
                    for p in graph.problems([key])
                    if p.kind in (ProblemKind.UNREADABLE, ProblemKind.LVKIT_ERROR)
                    and p.stage in (ProblemStage.EXTRACT, ProblemStage.LOAD)
                ),
                None,
            )
            if load_error:
                status, reason = DependencyStatus.UNREADABLE, load_error.reason
            else:
                status, reason = DependencyStatus.MISSING, "dependency was not found"
        elif path is None:
            status, reason = DependencyStatus.UNRESOLVED, "no source file was recorded"
        else:
            status, reason = DependencyStatus.RESOLVED, None

        digest, resolved = None, None
        if status is DependencyStatus.RESOLVED and path is not None:
            try:
                resolved = vi_file_path(path).as_posix()
                digest = sha256_file(vi_bytes_file(path))
            except OSError as exc:
                status = (
                    DependencyStatus.UNRESOLVED
                    if isinstance(exc, FileNotFoundError)
                    else DependencyStatus.UNREADABLE
                )
                reason = "dependency could not be hashed"
                if exc.strerror:
                    reason += f" ({exc.strerror})"
                graph.record_problem(
                    key,
                    Problem(
                        label, ProblemStage.DESCRIBE, ProblemKind.UNREADABLE, reason
                    ),
                    node_type=graph.node_type(key),
                )

        entries.append(
            asdict(
                DependencyProvenance(
                    saved.stored, resolved, label, digest, saved.found, status, reason
                )
            )
        )
    entries.sort(key=lambda e: (e["recorded_path"] or "", e["dependency"] or ""))
    return {"walked": graph.dependencies_walked(vi), "files": entries}
