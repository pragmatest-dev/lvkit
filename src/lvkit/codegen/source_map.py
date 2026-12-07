"""Map surviving generated Python statements to their originating VI nodes."""

from __future__ import annotations

import ast
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from lvkit.cache_paths import sha256_file
from lvkit.graph.llb_members import vi_bytes_file
from lvkit.run_report import UnreadableVIError

from .errors import CodeGenError

if TYPE_CHECKING:
    from lvkit.graph.models import AnyGraphNode


@dataclass(frozen=True)
class StatementOrigin:
    """The block-diagram node a statement came from, named as lvnet names it after
    ``#``: ``structure`` and ``frame`` say where the node sits (the structure's uid
    and the frame's position in it); ``vi`` is set only in a module that holds the
    bodies of several VIs, for a VI other than the module's own."""

    node: str
    structure: str | None
    frame: str | None
    vi: str | None = None

    @classmethod
    def from_graph(
        cls, uid: str, parent: str | None, frame: str | int | None
    ) -> StatementOrigin:
        return cls(
            "#" + uid.rsplit("::", 1)[-1],
            "#" + parent.rsplit("::", 1)[-1] if parent else None,
            None if frame is None else str(frame),
        )

    def as_json(self) -> dict[str, str | None]:
        data: dict[str, str | None] = {
            "node": self.node,
            "structure": self.structure,
            "frame": self.frame,
        }
        if self.vi is not None:
            data["vi"] = self.vi
        return data


@dataclass(frozen=True)
class SourceSpan:
    line: int
    end_line: int
    origin: StatementOrigin


@dataclass
class SourceMapBuild:
    """The spans of one module, gathered while it is built. A failed check while
    reading them is kept in ``error`` and raised when the map is written, after
    the module: a map problem never costs the module."""

    spans: list[SourceSpan] = field(default_factory=list)
    error: CodeGenError | None = None

    def read(self, module: ast.Module, source: str, vi: str) -> None:
        """Add the spans of ``module``, written as ``source``."""
        try:
            self.spans.extend(source_spans(module, source, vi))
        except CodeGenError as exc:
            self.error = exc


def mark(statements: list[ast.stmt], node: AnyGraphNode) -> None:
    origin = StatementOrigin.from_graph(node.id, node.parent, node.frame)
    mark_origin(statements, origin)


def mark_origin(statements: list[ast.stmt], origin: StatementOrigin) -> None:
    for statement in statements:
        if not hasattr(statement, "_lvkit_origin"):
            setattr(statement, "_lvkit_origin", origin)


def source_spans(module: ast.Module, source: str, vi: str) -> list[SourceSpan]:
    """Use actual emitted line numbers, after AST optimizations and unparsing.
    ``vi`` names the VI in the error of a module whose statements do not match."""
    original = [node for node in ast.walk(module) if isinstance(node, ast.stmt)]
    emitted = [
        node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.stmt)
    ]
    if [type(node) for node in original] != [type(node) for node in emitted]:
        raise CodeGenError(
            f"{vi}: the emitted Python has a different statement "
            "structure than the one built"
        )
    return sorted(
        (
            SourceSpan(written.lineno, written.end_lineno or written.lineno, origin)
            for node, written in zip(original, emitted, strict=True)
            if isinstance(
                (origin := getattr(node, "_lvkit_origin", None)), StatementOrigin
            )
        ),
        key=lambda span: (span.line, -span.end_line),
    )


def write_source_map(
    module_path: Path,
    vi_source_path: Path | None,
    vi_label: str,
    build: SourceMapBuild,
) -> None:
    """Write ``<module>.py.map.json`` beside the module written at
    ``module_path``: the digests of the VI file and of the module, and the
    spans. A failure (including a check that failed while the spans were
    read) leaves no map file."""
    if build.error is not None:
        raise build.error
    spans = build.spans
    sidecar = module_path.with_suffix(".py.map.json")
    try:
        if vi_source_path is None:
            raise UnreadableVIError(
                f"{vi_label} has no file to hash for its source map"
            )
        try:
            vi_sha256 = sha256_file(vi_bytes_file(vi_source_path))
        except OSError as exc:
            raise UnreadableVIError(
                f"could not hash the VI for its source map ({exc.strerror})",
                path=vi_source_path,
            ) from exc
        data: dict[str, Any] = {
            "version": 1,
            "vi": vi_label,
            "vi_sha256": vi_sha256,
            "python_sha256": hashlib.sha256(module_path.read_bytes()).hexdigest(),
            "spans": [
                {
                    "line": span.line,
                    "end_line": span.end_line,
                    "origin": span.origin.as_json(),
                }
                for span in spans
            ],
        }
        sidecar.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    except BaseException:
        sidecar.unlink(missing_ok=True)
        raise
