"""The file at a path a library, class or caller records for it.

LabVIEW records each member or dependency by path. The file there is the file
itself, else a member of a ``.llb`` archive on that path, else the one file in
its folder whose name differs only in case (LabVIEW file names are
case-insensitive). Loading and ``structure`` find a file through this one lookup.
"""

from __future__ import annotations

import re
from pathlib import Path

from .dependency_errors import AmbiguousVIReferenceError
from .llb_members import llb_member_copy

_CONTAINER_SUFFIXES = (".lvclass", ".lvlib")


def redirect_member_beside_container(cand: Path, leaf: str) -> Path:
    """Redirect a resolved dependency path from its OWNING container to the
    member's actual on-disk sibling.

    A class/library MEMBER's LinkSavePathRef tokens describe the owning
    container (e.g. ``['', 'TestCase.lvclass']``); the member's own filename
    is carried separately as ``leaf``, NOT in the tokens. So resolving those
    tokens yields the ``.lvclass``/``.lvlib`` file itself, which is not the
    member's file. Member files are stored BESIDE their container, so when
    ``cand`` is a ``.lvclass``/``.lvlib`` that isn't ``leaf`` itself (names
    compared without regard to case, as LabVIEW compares them), the member is
    the sibling ``container_dir/leaf``. Returns ``cand`` unchanged otherwise.
    Pure path math: it does not check that the file exists.
    """
    if cand.suffix.lower() in _CONTAINER_SUFFIXES and leaf.lower() != cand.name.lower():
        # A file name holds no separator: a name recorded as "/x.vi" or "\\x.vi" is
        # the file x.vi.
        return cand.with_name(re.split(r"[/\\]", leaf)[-1])
    return cand


def case_insensitive_match(directory: Path, filename: str) -> Path | None:
    """Single-directory case-insensitive filename match.

    LabVIEW class/typedef names are effectively case-insensitive — a type
    reference's recorded casing (e.g. ``DAQmx Module Runtime.lvclass``, from
    a TypeDesc ``Item``) can differ from the casing the file was actually
    SAVED under on disk (e.g. ``Daqmx Module runtime.lvclass``). An exact
    (case-sensitive) lookup is always tried first by the caller — this is
    only the fallback, so it never changes behavior on a case-sensitive
    filesystem where the exact name already matches. Several files that differ
    only in case raise ``AmbiguousVIReferenceError``; none gives ``None``.
    """
    target = filename.lower()
    try:
        matches = sorted(e for e in directory.iterdir() if e.name.lower() == target)
    except OSError:
        return None
    if len(matches) > 1:
        raise AmbiguousVIReferenceError(
            f"Ambiguous reference -- {filename!r} matches several files that "
            "differ only in case. Keep the one it names.",
            matches,
        )
    return matches[0] if matches else None


def locate_recorded(candidate: Path, leaf: str) -> Path | None:
    """The file at a dependency's recorded path ``candidate``: the file
    itself, else a member of a ``.llb`` archive on that path
    (``llb_member_copy``; the member's identity is that path, its bytes are read
    from the extracted copy), else the one file in that folder whose name
    differs only in case (several raise ``AmbiguousVIReferenceError``). A
    recorded class or library path whose dependency is a MEMBER (``leaf``) is the
    member's file beside it (``redirect_member_beside_container``). None when
    nothing is there: the dependency is missing."""
    candidate = redirect_member_beside_container(candidate, leaf)
    if candidate.exists():
        return candidate
    if llb_member_copy(candidate) is not None:
        return candidate
    return case_insensitive_match(candidate.parent, candidate.name)
