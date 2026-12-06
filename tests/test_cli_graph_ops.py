"""Tests for the CLI call-graph ops (cmd_graph_op): callers/callees/blast-radius.

The CLI twin of the MCP get_callers/get_callees/blast_radius tools. Driven
in-process against a synthetic index (a → b call edge) saved to the hermetic
per-test cache; no subprocess, no sample corpus.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from lvkit.cli import cmd_graph_op
from lvkit.index.model import NodeFact, NodeKind, VIFacts
from lvkit.index.store import save as save_index


def _args(
    command: str,
    vi: Path,
    project: Path,
    *,
    fmt: str = "table",
    depth: int | None = None,
    no_refresh: bool = True,
) -> argparse.Namespace:
    # no_refresh=True: synthetic facts with no real .vi files behind them, so
    # skip the build/refresh (which would rebuild from nothing and wipe the seed).
    return argparse.Namespace(
        command=command,
        vi=str(vi),
        project=str(project),
        format=fmt,
        depth=depth,
        no_refresh=no_refresh,
    )


def _seed(root: Path) -> None:
    """a.vi calls b.vi (a kind='vi' node whose callee_path is b's path)."""
    save_index(
        root,
        [
            VIFacts(
                path=str(root / "a.vi"),
                name="a.vi",
                qualified_name="Lib:a.vi",
                content_sha="a",
                nodes=[
                    NodeFact(
                        uid="call_b",
                        kind=NodeKind.VI,
                        name="b.vi",
                        qualified_name="Lib:b.vi",
                        callee_path=str(root / "b.vi"),
                    )
                ],
            ),
            VIFacts(
                path=str(root / "b.vi"),
                name="b.vi",
                qualified_name="Lib:b.vi",
                content_sha="b",
            ),
        ],
    )


def test_callers(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    _seed(tmp_path)
    rc = cmd_graph_op(_args("callers", tmp_path / "b.vi", tmp_path, fmt="json"))
    assert rc == 0
    assert json.loads(capsys.readouterr().out) == ["a.vi"]


def test_callees(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    _seed(tmp_path)
    rc = cmd_graph_op(_args("callees", tmp_path / "a.vi", tmp_path, fmt="json"))
    assert rc == 0
    assert json.loads(capsys.readouterr().out) == ["b.vi"]


def test_blast_radius_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    _seed(tmp_path)
    rc = cmd_graph_op(_args("blast-radius", tmp_path / "b.vi", tmp_path, fmt="json"))
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["impact_score"] == 1
    assert "a.vi" in payload["dependents"]


def test_blast_radius_table(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    _seed(tmp_path)
    rc = cmd_graph_op(_args("blast-radius", tmp_path / "b.vi", tmp_path))
    out = capsys.readouterr().out
    assert rc == 0
    assert "1 transitive dependent" in out
    assert "a.vi" in out


def test_no_index_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    rc = cmd_graph_op(_args("callers", tmp_path / "x.vi", tmp_path / "empty"))
    assert rc == 1
    assert "no index" in capsys.readouterr().err


def test_callers_refuses_empty_result_from_partial_index(tmp_path, capsys):
    # A describe-style warm of the callee does not index its possible callers.
    # A row from a deleted VI should not count toward current project coverage.
    caller = tmp_path / "Caller.vi"
    callee = tmp_path / "Callee.vi"
    deleted = tmp_path / "Deleted.vi"
    caller.touch()
    callee.touch()
    save_index(
        tmp_path,
        [
            VIFacts(path=str(callee), name=callee.name, content_sha="b"),
            VIFacts(path=str(deleted), name=deleted.name, content_sha="old"),
        ],
    )

    rc = cmd_graph_op(_args("callers", callee, tmp_path, fmt="json"))

    output = capsys.readouterr()
    assert rc == 1
    assert output.out == ""
    assert "index is incomplete (1 of 2 project VIs indexed)" in output.err
    assert "--no-refresh" in output.err
    assert "no callers" not in output.err


def test_callers_confirms_empty_result_from_complete_index(tmp_path, capsys):
    callee = tmp_path / "Callee.vi"
    callee.touch()
    save_index(tmp_path, [VIFacts(path=str(callee), name=callee.name, content_sha="b")])

    assert cmd_graph_op(_args("callers", callee, tmp_path, fmt="json")) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_callers_returns_known_paths_with_partial_status(tmp_path, capsys):
    _seed(tmp_path)
    for name in ("a.vi", "b.vi", "NotIndexed.vi"):
        (tmp_path / name).touch()

    assert cmd_graph_op(_args("callers", tmp_path / "b.vi", tmp_path, fmt="json")) == 3

    output = capsys.readouterr()
    assert json.loads(output.out) == ["a.vi"]
    assert "index is incomplete (2 of 3 project VIs indexed)" in output.err


def test_a_project_relative_path_is_accepted_as_the_vi(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    _seed(tmp_path)
    for vi in ("b.vi", str(tmp_path / "b.vi"), "Lib:b.vi"):
        rc = cmd_graph_op(_args("callers", Path(vi), tmp_path, fmt="json"))
        assert rc == 0
        assert json.loads(capsys.readouterr().out) == ["a.vi"]
