"""Fingerprint the files a VI's saved references actually resolved to."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from lvkit.cache_paths import sha256_file
from lvkit.llb_origin import vi_file_path

from .dependency_path import dependency_path
from .llb_members import vi_bytes_file

if TYPE_CHECKING:
    from .core import InMemoryVIGraph


@dataclass(frozen=True)
class DependencyProvenance:
    recorded_path: str | None
    resolved_path: str | None
    dependency: str
    sha256: str | None
    found_elsewhere: str | None
    status: str
    reason: str | None = None


def dependency_provenance(graph: InMemoryVIGraph, vi: str) -> dict[str, object]:
    """Direct dependency files for this VI, using the existing resolution graph.

    The logical path of an LLB member is its archive plus member name. Its
    digest is the member's bytes. No result depends on the extraction path.
    """
    entries = []
    for key in sorted(graph.get_vi_dependencies(vi)):
        saved = dependency_path(graph, key, vi)
        path = graph._dependency_file_path(key)
        # Labels have the same qualification and path rules as the other views.
        label = graph.key_label(key)
        problem = next((p for p in graph.problems([key]) if not p.is_note), None)
        if problem:
            status, reason = "unreadable", problem.reason
        elif saved.missing:
            status, reason = "missing", "recorded dependency was not found"
        elif path is None:
            status, reason = "unresolved", "no source file was recorded"
        else:
            status, reason = "resolved", None

        digest, resolved = None, None
        if status == "resolved" and path is not None:
            try:
                digest = sha256_file(vi_bytes_file(path))
                resolved = vi_file_path(path).as_posix()
            except FileNotFoundError:
                status, reason = "unresolved", "resolved file is unavailable"
            except OSError as exc:
                status, reason = "unreadable", exc.strerror

        entries.append(
            asdict(
                DependencyProvenance(
                    saved.stored, resolved, label, digest, saved.found, status, reason
                )
            )
        )
    return {"walked": graph.dependencies_walked(vi), "files": entries}
