"""Map surviving generated Python statements to their originating VI nodes."""

from __future__ import annotations

import ast
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lvkit.graph.models import AnyGraphNode


@dataclass(frozen=True)
class StatementOrigin:
    node_uid: str
    parent_uid: str | None
    frame: str | int | None

    @classmethod
    def from_graph(
        cls, uid: str, parent: str | None, frame: str | int | None
    ) -> StatementOrigin:
        return cls(
            uid.rsplit("::", 1)[-1],
            parent.rsplit("::", 1)[-1] if parent else None,
            frame,
        )


@dataclass(frozen=True)
class SourceSpan:
    line: int
    end_line: int
    origin: StatementOrigin


def mark(statements: list[ast.stmt], node: AnyGraphNode) -> None:
    origin = StatementOrigin.from_graph(node.id, node.parent, node.frame)
    mark_origin(statements, origin)


def mark_origin(statements: list[ast.stmt], origin: StatementOrigin) -> None:
    for statement in statements:
        if not hasattr(statement, "_lvkit_origin"):
            setattr(statement, "_lvkit_origin", origin)


def source_spans(module: ast.Module, source: str) -> list[SourceSpan]:
    """Use actual emitted line numbers, after AST optimizations and unparsing."""
    original = [node for node in ast.walk(module) if isinstance(node, ast.stmt)]
    emitted = [
        node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.stmt)
    ]
    if [type(node) for node in original] != [type(node) for node in emitted]:
        raise ValueError("the emitted Python has a different statement structure")
    return sorted(
        (
            SourceSpan(written.lineno, written.end_lineno or written.lineno, origin)
            for node, written in zip(original, emitted, strict=True)
            if isinstance(
                (origin := getattr(node, "_lvkit_origin", None)), StatementOrigin
            )
        ),
        key=lambda span: (span.line, span.end_line),
    )


def write_source_map(
    module: Path, vi_path: str, vi_sha256: str | None, spans: list[SourceSpan]
) -> None:
    """Write the sidecar for one ordinary VI module after the module is saved."""
    data = {
        "version": 1,
        "vi": vi_path,
        "vi_sha256": vi_sha256,
        "python_sha256": hashlib.sha256(module.read_bytes()).hexdigest(),
        "spans": [asdict(span) for span in spans],
    }
    module.with_suffix(".py.map.json").write_text(
        json.dumps(data, indent=2) + "\n", encoding="utf-8"
    )
