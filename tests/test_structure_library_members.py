"""`structure X.lvproj` counts the classes and libraries inside a library (#366)."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.cache_paths import LibraryRoots
from lvkit.structure import (
    discover_project_structure,
    discover_structure_from_lvproj,
    structure_vi_paths,
)

FIXTURE = Path(__file__).parent / "corpus" / "issues" / "29" / "Test LVKit"


def _paths(entries: list[dict]) -> list[str]:
    return [e["path"] for e in entries]


def test_a_project_lists_the_classes_inside_its_libraries() -> None:
    from_project = discover_structure_from_lvproj(
        FIXTURE / "Test LVKit.lvproj", LibraryRoots()
    )
    from_folder = discover_project_structure(FIXTURE, LibraryRoots())
    assert len(from_project["libraries"]) == 2
    assert len(from_project["classes"]) == 2
    assert len(structure_vi_paths(from_project)) == 3
    assert structure_vi_paths(from_project) == structure_vi_paths(from_folder)
    for key in ("libraries", "classes", "standalone_vis"):
        assert _paths_of(from_project[key]) == _paths_of(from_folder[key])


def _paths_of(entries: list) -> list[str]:
    return [e["path"] if isinstance(e, dict) else e for e in entries]


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _lvlib(path: Path, items: str) -> None:
    _write(
        path, f'<?xml version="1.0"?><Library LVVersion="25008000">{items}</Library>'
    )


def _lvclass(path: Path) -> None:
    _write(path, '<?xml version="1.0"?><LVClass LVVersion="25008000"></LVClass>')


def _lvproj(path: Path, items: str) -> None:
    _write(
        path,
        '<?xml version="1.0"?><Project Type="Project" LVVersion="25008000">'
        f'<Item Name="My Computer" Type="My Computer">{items}</Item></Project>',
    )


def test_a_class_listed_by_the_project_and_by_a_library_counts_once(
    tmp_path: Path,
) -> None:
    _lvclass(tmp_path / "P" / "C" / "C.lvclass")
    _lvlib(
        tmp_path / "P" / "L" / "L.lvlib",
        '<Item Name="C.lvclass" Type="LVClass" URL="../../C/C.lvclass"/>',
    )
    _lvproj(
        tmp_path / "P" / "P.lvproj",
        '<Item Name="L.lvlib" Type="Library" URL="../L/L.lvlib"/>'
        '<Item Name="C.lvclass" Type="LVClass" URL="../C/C.lvclass"/>',
    )
    structure = discover_structure_from_lvproj(
        tmp_path / "P" / "P.lvproj", LibraryRoots()
    )
    assert _paths(structure["classes"]) == ["C/C.lvclass"]


def test_a_library_nested_in_a_library_is_found_with_its_class(
    tmp_path: Path,
) -> None:
    _lvclass(tmp_path / "P" / "In" / "C" / "C.lvclass")
    _lvlib(
        tmp_path / "P" / "In" / "In.lvlib",
        '<Item Name="C.lvclass" Type="LVClass" URL="../C/C.lvclass"/>',
    )
    _lvlib(
        tmp_path / "P" / "Out" / "Out.lvlib",
        '<Item Name="In.lvlib" Type="Library" URL="../../In/In.lvlib"/>',
    )
    _lvproj(
        tmp_path / "P" / "P.lvproj",
        '<Item Name="Out.lvlib" Type="Library" URL="../Out/Out.lvlib"/>',
    )
    structure = discover_structure_from_lvproj(
        tmp_path / "P" / "P.lvproj", LibraryRoots()
    )
    assert _paths(structure["libraries"]) == ["In/In.lvlib", "Out/Out.lvlib"]
    assert _paths(structure["classes"]) == ["In/C/C.lvclass"]


def test_a_library_member_class_whose_file_is_absent_is_skipped(
    tmp_path: Path,
) -> None:
    _lvlib(
        tmp_path / "P" / "L" / "L.lvlib",
        '<Item Name="Gone.lvclass" Type="LVClass" URL="../Gone/Gone.lvclass"/>',
    )
    _lvproj(
        tmp_path / "P" / "P.lvproj",
        '<Item Name="L.lvlib" Type="Library" URL="../L/L.lvlib"/>',
    )
    structure = discover_structure_from_lvproj(
        tmp_path / "P" / "P.lvproj", LibraryRoots()
    )
    assert structure["classes"] == []
    assert _paths(structure["libraries"]) == ["L/L.lvlib"]


def test_a_member_above_the_project_folder_is_shown_by_its_file_name(
    tmp_path: Path,
) -> None:
    _lvclass(tmp_path / "C" / "C.lvclass")
    _lvlib(
        tmp_path / "P" / "L" / "L.lvlib",
        '<Item Name="C.lvclass" Type="LVClass" URL="../../../C/C.lvclass"/>',
    )
    _lvproj(
        tmp_path / "P" / "P.lvproj",
        '<Item Name="L.lvlib" Type="Library" URL="../L/L.lvlib"/>',
    )
    structure = discover_structure_from_lvproj(
        tmp_path / "P" / "P.lvproj", LibraryRoots()
    )
    assert _paths(structure["classes"]) == ["C.lvclass"]


def test_a_library_member_recorded_in_other_case_is_found(tmp_path: Path) -> None:
    _lvclass(tmp_path / "P" / "C" / "c.lvclass")
    if (tmp_path / "P" / "C" / "C.LVCLASS").exists():
        pytest.skip("case-insensitive filesystem")
    _lvlib(
        tmp_path / "P" / "L" / "L.lvlib",
        '<Item Name="C.lvclass" Type="LVClass" URL="../../C/C.lvclass"/>',
    )
    _lvproj(
        tmp_path / "P" / "P.lvproj",
        '<Item Name="L.lvlib" Type="Library" URL="../L/L.lvlib"/>',
    )
    structure = discover_structure_from_lvproj(
        tmp_path / "P" / "P.lvproj", LibraryRoots()
    )
    assert _paths(structure["classes"]) == ["C/c.lvclass"]
