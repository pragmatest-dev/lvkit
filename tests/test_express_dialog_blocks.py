"""The block VIs of the Display Message to User and File Dialog Express VIs
(``subDisplayMessage.vi``, ``subFile Dialog.vi``), as the Express VIs' saved copies
call them: the generated Python is run. The pane is the one the copies record (the
copy of Display Message to User in PicoScope3000Open.vi, the copy of File Dialog in
Select an Actor.vi). Display Message to User shows its dialog the way the other
dialog boxes do (``live_io.prompt``); the file dialog is the File Dialog function's
(no dialog is shown, the start path is the selection)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from lvkit.codegen.gaps import Gap
from tests.live_io_recorder import PromptRecorder
from tests.vilib_caller import BOOL, ERROR, PATH, STRING, run_catalog_call

DISPLAY = [
    "<vilib>",
    "express",
    "express output",
    "DisplayMessageBlock.llb",
    "subDisplayMessage.vi",
]
DISPLAY_PANE = [
    (5, "input", STRING),
    (7, "input", STRING),
    (8, "input", ERROR),
    (9, "input", BOOL),
    (10, "input", BOOL),
    (11, "input", STRING),
    (2, "output", BOOL),
    (0, "output", ERROR),
]
DISPLAY_SLOTS = {
    "second_name": 5,
    "first_name": 7,
    "enable": 9,
    "second_button": 10,
    "message": 11,
}
DISPLAY_TYPES = {"enable": BOOL, "second_button": BOOL}

FILE = [
    "<vilib>",
    "express",
    "express input",
    "FileDialogBlock.llb",
    "subFile Dialog.vi",
]
FILE_PANE = [
    (0, "input", PATH),
    (1, "input", STRING),
    (3, "input", STRING),
    (4, "output", PATH),
    (6, "output", ERROR),
    (7, "input", STRING),
    (8, "output", BOOL),
    (10, "output", BOOL),
    (11, "input", ERROR),
    (12, "input", STRING),
    (14, "input", STRING),
    (15, "output", ERROR),
]


def _display(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    recorder: PromptRecorder,
    gaps: list[Gap] | None = None,
    **given: Any,
) -> Any:
    inputs = {
        name: (DISPLAY_SLOTS[name], DISPLAY_TYPES.get(name, STRING)) for name in given
    }
    source, result = run_catalog_call(
        tmp_path,
        monkeypatch,
        DISPLAY,
        DISPLAY_PANE,
        inputs,
        {"ok": (2, BOOL)},
        {**given, "live_io": recorder},
        gaps=gaps,
    )
    assert "lvkit" not in source
    return result


def test_two_buttons_show_both_names_and_the_first_is_ok(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = PromptRecorder(0)
    result = _display(
        tmp_path,
        monkeypatch,
        recorder,
        message="Replace it?",
        first_name="Yes",
        second_name="No",
        enable=True,
        second_button=True,
    )
    assert recorder.dialogs == [("Replace it?", ["Yes", "No"], "")]
    assert result.ok is True


def test_the_second_button_makes_ok_false(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = PromptRecorder(1)
    result = _display(
        tmp_path,
        monkeypatch,
        recorder,
        message="Replace it?",
        first_name="OK",
        second_name="Cancel",
        enable=True,
        second_button=True,
    )
    assert result.ok is False


def test_without_the_second_button_only_the_first_is_shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = PromptRecorder(0)
    result = _display(
        tmp_path,
        monkeypatch,
        recorder,
        message="Done",
        first_name="OK",
        second_name="Cancel",
        enable=True,
        second_button=False,
    )
    assert recorder.dialogs == [("Done", ["OK"], "")]
    assert result.ok is True


def test_unwired_button_names_are_nis_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = PromptRecorder(0)
    _display(
        tmp_path,
        monkeypatch,
        recorder,
        message="Done",
        enable=True,
        second_button=True,
    )
    assert recorder.dialogs == [("Done", ["OK", "Cancel"], "")]


def test_a_disabled_express_vi_shows_no_dialog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = PromptRecorder(0)
    result = _display(
        tmp_path,
        monkeypatch,
        recorder,
        message="Never shown",
        enable=False,
        second_button=True,
    )
    assert recorder.dialogs == []
    assert result.ok is False


def test_an_unwired_enable_is_nis_default_true(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = PromptRecorder(0)
    result = _display(
        tmp_path, monkeypatch, recorder, message="Hi", second_button=False
    )
    assert recorder.dialogs == [("Hi", ["OK"], "")]
    assert result.ok is True


def test_display_second_button_with_no_value_is_a_gap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gaps: list[Gap] = []
    with pytest.raises(NotImplementedError, match="display_second_button"):
        run_catalog_call(
            tmp_path,
            monkeypatch,
            DISPLAY,
            DISPLAY_PANE,
            {"message": (11, STRING)},
            {"ok": (2, BOOL)},
            {"message": "Hi", "live_io": PromptRecorder(0)},
            gaps=gaps,
            runtime_not_implemented=True,
        )
    assert gaps


def _file_dialog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **given: Any
) -> Any:
    slots = {"start": 0, "prompt": 1, "button": 3, "name": 7, "pattern": 12}
    types = {"start": PATH}
    inputs = {name: (slots[name], types.get(name, STRING)) for name in given}
    source, result = run_catalog_call(
        tmp_path,
        monkeypatch,
        FILE,
        FILE_PANE,
        inputs,
        {"path": (4, PATH), "exists": (8, BOOL), "cancelled": (10, BOOL)},
        given,
    )
    assert "lvkit" not in source
    return result


def test_file_dialog_selects_the_start_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _file_dialog(
        tmp_path / "run",
        monkeypatch,
        start=tmp_path,
        prompt="Choose",
        button="Pick",
        name="a.txt",
        pattern="*.txt",
    )
    assert result.path == tmp_path
    assert result.exists is True
    assert result.cancelled is False


def test_file_dialog_of_a_path_that_does_not_exist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = tmp_path / "nothing.txt"
    result = _file_dialog(tmp_path / "run", monkeypatch, start=missing)
    assert result.path == missing
    assert result.exists is False


def test_file_dialog_with_no_start_path_has_not_a_path_and_no_last_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _file_dialog(tmp_path, monkeypatch, prompt="Choose")
    assert result.path is None
    assert result.exists is False
    assert result.cancelled is False
