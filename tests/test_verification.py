"""Verify one public VI and an archive through the manifest CLI."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from lvkit import cli
from lvkit.index.sql import QueryError, query_facts
from tests.test_llb_stream_lifetime import _write_archive

_VI = Path(__file__).parent / "corpus" / "issues" / "149" / "SV Sample.vi"
_CASES = Path(__file__).parent / "corpus" / "migration" / "verify" / "cases.json"


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file(path: Path) -> dict[str, str]:
    return {"path": str(path), "sha256": _digest(path.read_bytes())}


def _invoke(monkeypatch, path, *flags):
    monkeypatch.setattr(
        sys, "argv", ["lvkit", "verify", str(path), "--no-auto-vilib", *flags]
    )
    return cli.main()


def test_manifest_checks_real_vi_archive_and_generated_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    screenshot = tmp_path / "review.txt"
    screenshot.write_text("One write, followed by two reads.", encoding="utf-8")
    archive = _write_archive(
        tmp_path / "archive", "UCRF", {"member.vi": _VI.read_bytes()}
    )
    manifest = {
        "version": 1,
        "checks": [
            {
                "kind": "query",
                "name": "Shared Variable sites",
                "sources": [_file(_VI)],
                "load_mode": "none",
                "evidence": [{**_file(screenshot), "path": screenshot.name}],
                "sql": (
                    "SELECT kind, substr(uid, length(vi_path)+3) FROM node "
                    "WHERE kind='shared_variable' ORDER BY uid"
                ),
                "rows": [["shared_variable", uid] for uid in ("1033", "1112", "977")],
            },
            {
                "kind": "archive",
                "name": "Archive inventory",
                "source": _file(archive),
                "members": {"member.vi": _file(_VI)["sha256"]},
            },
            {
                "kind": "python",
                "name": "Generated Python",
                "source": _file(_VI),
                "cases": [{"inputs": {}, "output": {"error_out": None}}],
            },
        ],
    }
    path = tmp_path / "verify.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")

    assert _invoke(monkeypatch, path) == 3
    statuses = [c["status"] for c in json.loads(capsys.readouterr().out)["checks"]]
    assert statuses == ["passed", "passed", "skipped"]
    assert _invoke(monkeypatch, path, "--run-python") == 0
    checked = json.loads(capsys.readouterr().out)["checks"]
    assert all(c["status"] == "passed" for c in checked)
    assert checked[-1]["detail"] == "1 case(s)"

    manifest["checks"][0]["rows"] = manifest["checks"][0]["rows"][:1]
    manifest["checks"][2]["cases"][0]["output"] = {"error_out": True}
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert _invoke(monkeypatch, path, "--run-python") == 1
    checked = json.loads(capsys.readouterr().out)["checks"]
    assert "additional rows" in checked[0]["detail"]
    assert checked[1]["status"] == "passed"
    assert "case 1:" in checked[2]["detail"]


def test_native_array_golden_matches_generated_python(monkeypatch, capsys):
    assert _invoke(monkeypatch, _CASES, "--run-python") == 0
    (result,) = json.loads(capsys.readouterr().out)["checks"]
    assert result["status"] == "passed"
    assert result["detail"] == "2 case(s)"


def test_query_reports_problems_before_matching_rows(tmp_path, monkeypatch, capsys):
    from lvkit.graph import InMemoryVIGraph
    from lvkit.run_report import Problem, ProblemKind, ProblemStage

    original = InMemoryVIGraph.load_vi

    def load_with_problem(self, *args, **kwargs):
        key = original(self, *args, **kwargs)
        if key is not None:
            self.record_problem(
                key,
                Problem(
                    "VI",
                    ProblemStage.LOAD,
                    ProblemKind.VALUE_NOT_READ,
                    "saved value is unreadable",
                ),
            )
        return key

    monkeypatch.setattr(InMemoryVIGraph, "load_vi", load_with_problem)
    path = tmp_path / "verify.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "checks": [
                    {
                        "kind": "query",
                        "name": "Valid rows from a partial graph",
                        "sources": [_file(_VI)],
                        "sql": "SELECT 1",
                        "rows": [[1]],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    assert _invoke(monkeypatch, path) == 1
    (result,) = json.loads(capsys.readouterr().out)["checks"]
    assert "saved value is unreadable" in result["detail"]


def test_invalid_manifest_is_usage_error(tmp_path, monkeypatch, capsys):
    path = tmp_path / "verify.json"
    path.write_text('{"version": 2, "checks": []}', encoding="utf-8")
    assert _invoke(monkeypatch, path) == 2
    captured = capsys.readouterr()
    assert "version" in captured.err
    assert captured.out == ""


def test_query_checks_are_read_only():
    with pytest.raises(QueryError, match="only read-only"):
        query_facts([], "DELETE FROM vis")


def test_changed_review_evidence_fails_before_the_query(tmp_path, monkeypatch, capsys):
    screenshot = tmp_path / "diagram.png"
    screenshot.write_bytes(b"first revision")
    evidence = _file(screenshot)
    screenshot.write_bytes(b"different revision")
    path = tmp_path / "verify.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "checks": [
                    {
                        "kind": "query",
                        "name": "Reviewed source",
                        "sources": [_file(_VI)],
                        "evidence": [evidence],
                        "sql": "SELECT 1",
                        "rows": [[1]],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    assert _invoke(monkeypatch, path) == 1
    (result,) = json.loads(capsys.readouterr().out)["checks"]
    assert "diagram.png: SHA-256 mismatch" in result["detail"]
