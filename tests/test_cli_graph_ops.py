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

from lvkit import lv_detect
from lvkit.cli import cmd_graph_op, command_run
from lvkit.index.model import NodeFact, NodeKind, VIFacts
from lvkit.index.store import save as save_index
from lvkit.run_report import Problem, ProblemKind, ProblemStage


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
        no_auto_vilib=True,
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


def test_a_host_labview_is_not_detected_with_no_auto_vilib(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
):
    vilib = tmp_path / "vi.lib"
    vilib.mkdir()
    found = lv_detect.DetectedLabVIEW(
        install_dir=tmp_path,
        vilib_root=vilib,
        userlib_root=None,
        version="25.3.6",
        source="fake",
    )
    monkeypatch.setattr(lv_detect, "detect_labview", lambda *a, **k: found)
    _seed(tmp_path)
    rc = cmd_graph_op(_args("callers", tmp_path / "b.vi", tmp_path, fmt="json"))
    assert rc == 0
    assert "auto-detected" not in capsys.readouterr().err


def test_no_index_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    rc = cmd_graph_op(_args("callers", tmp_path / "x.vi", tmp_path / "empty"))
    assert rc == 1
    assert "no index" in capsys.readouterr().err


def _partial(root: Path) -> None:
    """a.vi calls b.vi and is indexed; NotIndexed.vi is a project file with no row."""
    _seed(root)
    for name in ("a.vi", "b.vi", "NotIndexed.vi"):
        (root / name).touch()


def _empty_partial(root: Path) -> None:
    """Callee.vi is indexed with no callers; Missing.vi has no row."""
    save_index(
        root,
        [VIFacts(path=str(root / "Callee.vi"), name="Callee.vi", content_sha="b")],
    )
    for name in ("Callee.vi", "Missing.vi"):
        (root / name).touch()


_MISSING_LINE = (
    "warning: NotIndexed.vi: index: not in the index; rerun without --no-refresh"
)


def test_callers_partial_index_with_callers_is_partial(tmp_path, capsys):
    _partial(tmp_path)

    rc = cmd_graph_op(_args("callers", tmp_path / "b.vi", tmp_path, fmt="json"))

    output = capsys.readouterr()
    assert rc == 3
    assert json.loads(output.out) == ["a.vi"]
    assert output.err.splitlines() == [
        _MISSING_LINE,
        "Partial: 1 problem(s)",
        f"  {_MISSING_LINE}",
    ]


def test_callers_partial_index_without_callers_is_stopped(tmp_path, capsys):
    _empty_partial(tmp_path)

    rc = cmd_graph_op(_args("callers", tmp_path / "Callee.vi", tmp_path, fmt="json"))

    output = capsys.readouterr()
    assert rc == 1
    assert output.out == ""
    assert output.err.splitlines() == [
        "warning: Missing.vi: index: not in the index; rerun without --no-refresh",
        "Stopped: 1 problem(s)",
        "  warning: Missing.vi: index: not in the index; rerun without --no-refresh",
    ]


def test_blast_radius_partial_index_with_dependents_is_partial(tmp_path, capsys):
    _partial(tmp_path)

    rc = cmd_graph_op(_args("blast-radius", tmp_path / "b.vi", tmp_path))

    output = capsys.readouterr()
    assert rc == 3
    assert output.out.splitlines() == [
        "1 transitive dependent(s) of b.vi:",
        "  a.vi",
    ]
    assert output.err.splitlines() == [
        _MISSING_LINE,
        "Partial: 1 problem(s)",
        f"  {_MISSING_LINE}",
    ]


@pytest.mark.parametrize("fmt", ["table", "json"])
def test_blast_radius_partial_index_without_dependents_is_stopped(
    tmp_path, capsys, fmt
):
    _empty_partial(tmp_path)

    rc = cmd_graph_op(_args("blast-radius", tmp_path / "Callee.vi", tmp_path, fmt=fmt))

    output = capsys.readouterr()
    assert rc == 1
    assert output.out == ""
    assert output.err.splitlines()[1:] == [
        "Stopped: 1 problem(s)",
        "  warning: Missing.vi: index: not in the index; rerun without --no-refresh",
    ]


def test_callers_confirms_empty_result_from_complete_index(tmp_path, capsys):
    callee = tmp_path / "Callee.vi"
    callee.touch()
    save_index(tmp_path, [VIFacts(path=str(callee), name=callee.name, content_sha="b")])

    assert cmd_graph_op(_args("callers", callee, tmp_path, fmt="json")) == 0
    output = capsys.readouterr()
    assert json.loads(output.out) == []
    assert output.err == "note: " + str(callee) + " has no callers in the index\n"


def test_a_vi_already_recorded_unreadable_is_not_reported_twice(tmp_path, capsys):
    _empty_partial(tmp_path)
    args = _args("callers", tmp_path / "Callee.vi", tmp_path, fmt="json")
    real = command_run

    def run_with_unreadable(a, input_path=None, root=None):
        run = real(a, input_path, root)
        run.add(
            Problem(
                vi="Missing.vi",
                key=str((tmp_path / "Missing.vi").resolve()),
                stage=ProblemStage.INDEX,
                kind=ProblemKind.UNREADABLE,
                reason="could not be read",
            )
        )
        return run

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("lvkit.cli.command_run", run_with_unreadable)
        rc = cmd_graph_op(args)

    err = capsys.readouterr().err
    assert rc == 1
    assert err.splitlines() == [
        "warning: Missing.vi: index: could not be read",
        "Stopped: 1 problem(s)",
        "  warning: Missing.vi: index: could not be read",
    ]


def test_a_project_relative_path_is_accepted_as_the_vi(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    _seed(tmp_path)
    for vi in ("b.vi", str(tmp_path / "b.vi"), "Lib:b.vi"):
        rc = cmd_graph_op(_args("callers", Path(vi), tmp_path, fmt="json"))
        assert rc == 0
        assert json.loads(capsys.readouterr().out) == ["a.vi"]
