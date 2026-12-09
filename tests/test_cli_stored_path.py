"""A command takes a path as lvkit prints it: ``<userlib>/…`` is found in the
``--userlib`` folder, and a VI inside an ``.llb`` is named through its archive."""

from __future__ import annotations

import hashlib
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


_HASH_FIXTURE = Path(__file__).parent / "corpus/migration/dependency-provenance"
_CALLEE_SHA256 = "896b63fabfac6d64c982eb9b93e03a59c8cffdb8c145e1f578665893023821e3"


def _moved_subvi(tmp_path: Path) -> tuple[list[str], Path]:
    caller = tmp_path / "property_write_read_harness.vi"
    shutil.copyfile(_HASH_FIXTURE / caller.name, caller)
    search = tmp_path / "fallback"
    search.mkdir()
    callee = search / "property_write_read.vi"
    shutil.copyfile(_HASH_FIXTURE / callee.name, callee)
    flags = [
        "describe",
        str(caller),
        "--format",
        "json",
        "-v",
        "--dependency-hashes",
        "--no-auto-vilib",
        "--search-path",
        str(search),
    ]
    return flags, callee


def test_dependency_hashes_hash_a_subvi_found_on_the_search_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    flags, callee = _moved_subvi(tmp_path)
    assert _lvkit(monkeypatch, *flags) == 0
    (entry,) = json.loads(capsys.readouterr().out)["dependencies"]
    assert entry["path"] == "./property_write_read.vi"
    assert entry["found"] == "./fallback/property_write_read.vi"
    assert entry["sha256"] == hashlib.sha256(callee.read_bytes()).hexdigest()
    assert entry["sha256"] == _CALLEE_SHA256


def test_without_the_flag_the_dependencies_carry_no_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    flags, _ = _moved_subvi(tmp_path)
    assert _lvkit(monkeypatch, *flags) == 0
    hashed = json.loads(capsys.readouterr().out)
    plain_flags = [f for f in flags if f != "--dependency-hashes"]
    assert _lvkit(monkeypatch, *plain_flags) == 0
    plain = json.loads(capsys.readouterr().out)
    assert plain["dependencies"][0]["sha256"] is None
    hashed["dependencies"][0]["sha256"] = None
    assert plain == hashed


@pytest.mark.parametrize(
    "error", [PermissionError(13, "access denied"), FileNotFoundError(2, "gone")]
)
def test_an_unreadable_dependency_has_no_hash_and_is_a_problem(
    error: OSError,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    flags, _ = _moved_subvi(tmp_path)

    def unreadable(path: Path) -> str:
        raise error

    monkeypatch.setattr("lvkit.graph.dependency_hash.sha256_file", unreadable)
    assert _lvkit(monkeypatch, *flags) == 3
    captured = capsys.readouterr()
    (entry,) = json.loads(captured.out)["dependencies"]
    assert entry["sha256"] is None
    assert captured.err.startswith(
        "warning: fallback/property_write_read.vi: describe: "
        f"could not be read to compute its SHA-256 ({error.strerror})\n"
    )


@pytest.mark.parametrize(
    "flags", [["--format", "json"], ["-v"], ["--format", "lvnet", "-v"]]
)
def test_dependency_hashes_need_json_and_verbose(
    flags: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    argv = ["describe", str(_VI), "--dependency-hashes", *flags]
    assert _lvkit(monkeypatch, *argv) == 2
    assert capsys.readouterr().err == (
        "Error: --dependency-hashes needs --format json -v\n"
    )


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
