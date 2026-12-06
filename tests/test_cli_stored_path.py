"""A command takes a path as lvkit prints it: ``<userlib>/…`` is found in the
``--userlib`` folder, and a VI inside an ``.llb`` is named through its archive."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from lvkit import cli
from tests.test_llb_stream_lifetime import _write_archive

_VI = Path(__file__).parent / "corpus/issues/36/bundle-unbundle-names.vi"


def _lvkit(monkeypatch: pytest.MonkeyPatch, *argv: str) -> int:
    monkeypatch.setattr(sys, "argv", ["lvkit", *argv])
    return cli.main()


def _userlib(tmp_path: Path) -> Path:
    ulib = tmp_path / "ulib"
    (ulib / "Sub").mkdir(parents=True)
    shutil.copy(_VI, ulib / "Sub" / "X.vi")
    return ulib


def test_describe_finds_a_userlib_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ulib = _userlib(tmp_path)
    real = ["--userlib", str(ulib), "--no-auto-vilib"]
    assert _lvkit(monkeypatch, "describe", str(ulib / "Sub" / "X.vi"), *real) == 0
    expected = capsys.readouterr().out
    assert expected
    assert _lvkit(monkeypatch, "describe", "<userlib>/Sub/X.vi", *real) == 0
    assert capsys.readouterr().out == expected


def test_a_missing_stored_path_names_what_was_tried(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ulib = _userlib(tmp_path)
    code = _lvkit(
        monkeypatch,
        "describe",
        "<userlib>/Sub/Gone.vi",
        "--userlib",
        str(ulib),
        "--no-auto-vilib",
    )
    err = capsys.readouterr().err
    assert code == 2
    assert "Path not found: <userlib>/Sub/Gone.vi" in err
    assert f"tried: {ulib / 'Sub' / 'Gone.vi'}" in err


def test_a_stored_path_without_its_folder_names_the_flag(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code = _lvkit(monkeypatch, "describe", "<userlib>/Sub/X.vi", "--no-auto-vilib")
    err = capsys.readouterr().err
    assert code == 2
    assert "--userlib" in err


def test_describe_takes_a_vi_inside_an_llb(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    archive = _write_archive(
        tmp_path / "vi.lib" / "Utility", "UCRF", {"member.vi": _VI.read_bytes()}
    )
    flags = ["--vilib", str(tmp_path / "vi.lib"), "--no-auto-vilib"]
    assert _lvkit(monkeypatch, "describe", str(archive / "member.vi"), *flags) == 0
    expected = capsys.readouterr().out
    assert expected
    stored = f"<vilib>/Utility/{archive.name}/member.vi"
    assert _lvkit(monkeypatch, "describe", stored, *flags) == 0
    assert capsys.readouterr().out == expected


def test_dependency_provenance_marks_a_walk_skipped_in_none_mode(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    flags = ["--format", "json", "--load-mode", "none", "--no-auto-vilib"]
    assert _lvkit(monkeypatch, "describe", str(_VI), *flags) == 0
    before = json.loads(capsys.readouterr().out)
    assert (
        _lvkit(monkeypatch, "describe", str(_VI), *flags, "--dependency-provenance")
        == 0
    )
    after = json.loads(capsys.readouterr().out)
    assert after.pop("dependency_provenance") == {"walked": False, "files": []}
    assert after == before


def test_dependency_provenance_reports_fallback_for_native_subvi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = Path(__file__).parent / "corpus" / "migration" / "dependency-provenance"
    caller = tmp_path / "property_write_read_harness.vi"
    shutil.copyfile(fixture / caller.name, caller)
    search = tmp_path / "fallback"
    search.mkdir()
    callee = search / "property_write_read.vi"
    shutil.copyfile(fixture / callee.name, callee)
    flags = [
        "describe",
        str(caller),
        "--format",
        "json",
        "--dependency-provenance",
        "--no-auto-vilib",
        "--search-path",
        str(search),
    ]
    assert _lvkit(monkeypatch, *flags) == 0
    (result,) = json.loads(capsys.readouterr().out)["dependency_provenance"]["files"]
    assert result["recorded_path"] == "./property_write_read.vi"
    assert result["resolved_path"] == callee.resolve().as_posix()
    assert result["found_elsewhere"] == "./fallback/property_write_read.vi"
    assert result["sha256"] == (
        "896b63fabfac6d64c982eb9b93e03a59c8cffdb8c145e1f578665893023821e3"
    )

    def unreadable(path: Path) -> str:
        raise PermissionError(13, "access denied", path)

    monkeypatch.setattr("lvkit.graph.dependency_provenance.sha256_file", unreadable)
    assert _lvkit(monkeypatch, *flags) == 3
    captured = capsys.readouterr()
    (result,) = json.loads(captured.out)["dependency_provenance"]["files"]
    assert result["status"] == "unreadable"
    assert result["resolved_path"] == callee.resolve().as_posix()
    assert result["sha256"] is None
    assert "dependency could not be hashed" in captured.err


def test_callers_names_the_flag_the_command_lacks_when_no_folder_is_found(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("lvkit.lv_detect.detect_labview", lambda: None)
    code = _lvkit(monkeypatch, "callers", "<userlib>/Sub/X.vi", str(tmp_path))
    err = capsys.readouterr().err
    assert code == 2
    assert "Path not found: <userlib>/Sub/X.vi" in err
    assert "--userlib" in err
