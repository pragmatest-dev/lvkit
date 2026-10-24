"""NI vi.lib file-system VIs, as NI's public pages describe them.

* Check if File or Folder Exists VI
* Get File Extension VI
* Create Directory Recursive VI
* Recursive File List VI

(labview-api-ref, ``vi-lib/utility/libraryn-llb/<name>-vi.html``.) A LabVIEW path
is a ``pathlib.Path`` here; every function takes a ``str`` or a ``Path``.
"""

from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path
from typing import NamedTuple

_SEPARATORS = re.compile(r"[\\/]")


def check_if_file_or_folder_exists(path: str | Path) -> bool:
    """True when ``path`` exists on disk. An empty path refers to the list of
    drives (macOS: mounted volumes; Linux: the root directory), so it exists."""
    text = str(path)
    if text == "":
        return True
    return os.path.exists(text)


class FileNameParts(NamedTuple):
    """The pieces Get File Extension returns."""

    filename_without_extension: str
    lowercase_file_extension: str
    unmodified_file_extension: str


def split_file_extension(file: str | Path) -> FileNameParts:
    """Split the last component of ``file`` at its last period: the name without
    directory path, period or extension (original case), the extension without
    the period in lowercase, and the extension without the period as written.
    A name with no period has an empty extension."""
    name = _SEPARATORS.split(str(file))[-1]
    stem, period, extension = name.rpartition(".")
    if not period:
        stem, extension = name, ""
    return FileNameParts(stem, extension.lower(), extension)


def create_directory_recursive(
    directory: str | Path, permissions: int = 0o755
) -> list[Path]:
    """Create ``directory`` and the parent directories it needs. Returns the
    paths created, outermost first; a directory that already exists is left
    alone and nothing is returned for it. ``permissions`` is the Unix mode
    (``rwxr-xr-x`` is 493)."""
    target = Path(directory)
    missing: list[Path] = []
    for candidate in (target, *target.parents):
        if candidate.exists():
            break
        missing.append(candidate)
    for created in reversed(missing):
        created.mkdir(mode=permissions & 0o777, exist_ok=True)
    return list(reversed(missing))


class RecursiveFileList(NamedTuple):
    """The lists Recursive File List returns."""

    all_folders: list[Path]
    all_files_in_dir: list[Path]
    number_of_files: int


def recursive_file_list(
    folder_path: str | Path,
    pattern: str = "",
    folders_to_exclude: list[str] | None = None,
    treat_llbs_as_folders: bool = False,
    continue_recursing_on_error: bool = False,
) -> RecursiveFileList:
    """List every file under ``folder_path`` whose name matches ``pattern``
    (``?`` is one character, ``*`` any run; an empty pattern matches every
    file) and every folder under it. Folders named in ``folders_to_exclude``
    (case-insensitive) are neither listed nor entered. An LLB is a file unless
    ``treat_llbs_as_folders``, when it is listed as a folder and not entered.
    An error in a folder stops the listing unless ``continue_recursing_on_error``.
    Names come back sorted within each folder."""
    excluded = {name.lower() for name in folders_to_exclude or []}
    match = pattern or "*"
    folders: list[Path] = []
    files: list[Path] = []

    def visit(folder: Path, top: bool) -> None:
        try:
            entries = sorted(os.scandir(folder), key=lambda entry: entry.name)
        except OSError:
            if top or not continue_recursing_on_error:
                raise
            return
        subfolders: list[Path] = []
        for entry in entries:
            path = folder / entry.name
            is_llb = entry.name.lower().endswith(".llb")
            if entry.is_dir() and entry.name.lower() not in excluded:
                folders.append(path)
                subfolders.append(path)
            elif is_llb and treat_llbs_as_folders:
                folders.append(path)
            elif not entry.is_dir() and fnmatch.fnmatch(entry.name, match):
                files.append(path)
        for subfolder in subfolders:
            visit(subfolder, False)

    visit(Path(folder_path), True)
    return RecursiveFileList(folders, files, len(files))


def default_data_directory() -> Path:
    """The Default Data Directory: the ``LabVIEW Data`` folder LabVIEW's
    installer creates in the operating system's default file directory (the
    user's Documents folder)."""
    return Path.home() / "Documents" / "LabVIEW Data"
