"""File-system functions of the File I/O palette that generated code calls."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Sequence
from pathlib import Path


def temporary_directory() -> Path:
    """NI's Temporary Directory: "the path to the temporary directory", which
    "you can set ... in the Options dialog box" and which "does not change the
    system temporary directory". Generated code has no Options dialog, so this is
    the system temporary directory."""
    return Path(tempfile.gettempdir())


def _lines(text: str | Sequence[str]) -> str:
    """The text Write to Text File writes. NI: the function "appends
    platform-dependent, end-of-line (EOL) characters to the elements of an array";
    a string is written as it is, with its line breaks in the platform's form
    (the "Convert EOL" menu item is checked by default)."""
    if isinstance(text, str):
        return text.replace("\r\n", "\n").replace("\n", os.linesep)
    return "".join(line + os.linesep for line in text)


def write_text_file(file: object, text: str | Sequence[str]) -> None:
    """NI's Write to Text File. Wired with a path, "the function opens or creates
    the file before writing to it and replaces any previous file contents"; an
    empty or relative path is an error. Wired with an open file, "writing begins
    at the current file position" and the file stays open."""
    data = _lines(text)
    if hasattr(file, "write"):
        if "b" in getattr(file, "mode", ""):
            file.write(data.encode("latin-1"))  # type: ignore[attr-defined]
        else:
            file.write(data)  # type: ignore[attr-defined]
        return
    if file is None:
        raise NotImplementedError(
            "Write to Text File with no file wired shows a file dialog, which"
            " generated code cannot show"
        )
    path = Path(str(file))
    if not path.is_absolute():
        raise ValueError(f"Write to Text File needs an absolute path, got {file!r}")
    with open(path, "w", encoding="latin-1", newline="") as stream:
        stream.write(data)
