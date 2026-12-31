"""`lvkit structure` accepting a .lvproj (#32).

Two layers: a corpus-backed case (skipped when the local-only samples aren't
present) that exercises real .lvclass parsing through the project's member
list, and a self-contained case that builds a synthetic .lvproj to pin down
the membership rules (explicit list, external/alias members excluded,
class-directory VIs not double-counted as standalone) without needing any
LabVIEW binaries.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path, PureWindowsPath

import pytest

from lvkit.cache_paths import LibraryRoots
from lvkit.library_folders import is_symbolic_root
from lvkit.structure import (
    discover_structure_from_lvproj,
    resolve_item_url,
    structure_vi_paths,
)
from tests.samples import SAMPLES_ROOT

EXAMPLE_LVPROJ = SAMPLES_ROOT.joinpath(
    "JKI-VI-Tester/source/Examples/VI Tester Example.lvproj"
)


@pytest.mark.needs_samples
def test_lvproj_resolves_member_classes_from_corpus() -> None:
    if not EXAMPLE_LVPROJ.exists():
        pytest.skip(f"Sample not available: {EXAMPLE_LVPROJ}")

    structure = discover_structure_from_lvproj(EXAMPLE_LVPROJ, LibraryRoots())

    class_names = {c["name"] for c in structure["classes"]}
    assert class_names == {"Merge Errors TestCase", "Queue TestCase"}
    # Each class's methods are resolved from its .lvclass (not left empty).
    assert all(c["methods"] for c in structure["classes"])
    # The class method VIs live under the class dirs -> not standalone.
    assert structure["standalone_vis"] == []


def _write_lvproj(path: Path, items: str) -> None:
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Project Name="P" Type="Project" LVVersion="8208000">\n'
        '<Item Name="My Computer" Type="My Computer">\n'
        f"{items}\n"
        "</Item>\n"
        "</Project>\n",
        encoding="utf-8",
    )


class TestSyntheticLvproj:
    def test_only_on_disk_vis_are_included(self, tmp_path: Path) -> None:
        # A real VI file next to the project, plus a vi.lib alias member that
        # has no file on disk -- the alias is an external dependency and must
        # be excluded, exactly as a directory scan would exclude it.
        (tmp_path / "Top.vi").write_bytes(b"")
        proj = tmp_path / "P.lvproj"
        _write_lvproj(
            proj,
            '<Item Name="Top.vi" Type="VI" URL="Top.vi"/>\n'
            '<Item Name="Dep.vi" Type="VI" URL="/&lt;vilib&gt;/dep/Dep.vi"/>',
        )

        structure = discover_structure_from_lvproj(proj, LibraryRoots())

        assert structure["standalone_vis"] == ["Top.vi"]
        assert structure["libraries"] == []
        assert structure["classes"] == []

    def test_vi_in_subfolder_keeps_relative_path(self, tmp_path: Path) -> None:
        sub = tmp_path / "Sub"
        sub.mkdir()
        (sub / "Inner.vi").write_bytes(b"")
        proj = tmp_path / "P.lvproj"
        _write_lvproj(proj, '<Item Name="Inner.vi" Type="VI" URL="Sub/Inner.vi"/>')

        structure = discover_structure_from_lvproj(proj, LibraryRoots())

        assert structure["standalone_vis"] == ["Sub/Inner.vi"]


def _write_project(path: Path, targets: str) -> None:
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Project Type="Project" LVVersion="8208000">\n'
        f"{targets}\n"
        "</Project>\n",
        encoding="utf-8",
    )


class TestTargetNesting:
    """VIs declared under a non-My-Computer target (RT CompactRIO, FPGA Target,
    nested chassis/folders) are project members like any other (#131)."""

    def test_vis_under_rt_and_fpga_targets_are_listed(self, tmp_path: Path) -> None:
        for rel in ("rt/Main.vi", "fpga/Top.vi", "fpga/Sub/Helper.vi", "pc/Host.vi"):
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / rel).write_bytes(b"")
        proj = tmp_path / "P.lvproj"
        _write_project(
            proj,
            '<Item Name="My Computer" Type="My Computer">\n'
            '<Item Name="Host.vi" Type="VI" URL="pc/Host.vi"/>\n'
            "</Item>\n"
            '<Item Name="cRIO-9030" Type="RT CompactRIO">\n'
            '<Property Name="alias.name" Type="Str">cRIO-9030</Property>\n'
            '<Item Name="Main.vi" Type="VI" URL="rt/Main.vi"/>\n'
            '<Item Name="Chassis" Type="RT Chassis">\n'
            '<Item Name="FPGA Target" Type="FPGA Target">\n'
            '<Item Name="Top.vi" Type="VI" URL="fpga/Top.vi"/>\n'
            '<Item Name="Helpers" Type="Folder">\n'
            '<Item Name="Helper.vi" Type="VI" URL="fpga/Sub/Helper.vi"/>\n'
            "</Item>\n</Item>\n</Item>\n</Item>",
        )

        structure = discover_structure_from_lvproj(proj, LibraryRoots())

        assert structure["standalone_vis"] == [
            "fpga/Sub/Helper.vi",
            "fpga/Top.vi",
            "pc/Host.vi",
            "rt/Main.vi",
        ]

    def test_classes_and_libraries_under_a_target_are_listed(
        self, tmp_path: Path
    ) -> None:
        lib = tmp_path / "Lib.lvlib"
        lib.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Library LVVersion="20008000"></Library>\n',
            encoding="utf-8",
        )
        proj = tmp_path / "P.lvproj"
        _write_project(
            proj,
            '<Item Name="RT" Type="RT CompactRIO">\n'
            '<Item Name="Lib.lvlib" Type="Library" URL="Lib.lvlib"/>\n'
            "</Item>",
        )

        structure = discover_structure_from_lvproj(proj, LibraryRoots())

        assert [lb["path"] for lb in structure["libraries"]] == ["Lib.lvlib"]


class TestLibraryAndClassOnlyProject:
    """A project that declares only a library and a class under a target still
    counts and lists every VI those files contain (#131)."""

    def _project(self, tmp_path: Path) -> Path:
        (tmp_path / "lib").mkdir()
        (tmp_path / "cls").mkdir()
        for rel in ("lib/a.vi", "lib/b.vi", "cls/m.vi"):
            (tmp_path / rel).write_bytes(b"")
        (tmp_path / "lib" / "Lib.lvlib").write_text(
            '<?xml version="1.0"?><Library>'
            '<Item Name="a.vi" Type="VI" URL="a.vi"/>'
            '<Item Name="Private" Type="Folder">'
            '<Item Name="b.vi" Type="VI" URL="b.vi"/></Item></Library>',
            encoding="utf-8",
        )
        (tmp_path / "cls" / "C.lvclass").write_text(
            '<?xml version="1.0"?><LVClass>'
            '<Item Name="m.vi" Type="VI" URL="m.vi"/></LVClass>',
            encoding="utf-8",
        )
        proj = tmp_path / "P.lvproj"
        _write_project(
            proj,
            '<Item Name="cRIO" Type="RT CompactRIO">\n'
            '<Item Name="Lib.lvlib" Type="Library" URL="lib/Lib.lvlib"/>\n'
            '<Item Name="C.lvclass" Type="LVClass" URL="cls/C.lvclass"/>\n'
            "</Item>",
        )
        return proj

    def test_member_vis_are_counted_and_listed(self, tmp_path: Path) -> None:
        structure = discover_structure_from_lvproj(
            self._project(tmp_path), LibraryRoots()
        )
        assert structure["standalone_vis"] == []
        assert structure_vi_paths(structure) == ["cls/m.vi", "lib/a.vi", "lib/b.vi"]

    def test_cli_text_and_json_report_the_total(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from lvkit.cli import main

        def run(*args: str) -> int:
            monkeypatch.setattr(sys, "argv", ["lvkit", *args])
            return main()

        proj = self._project(tmp_path)
        assert run("structure", str(proj)) == 0
        text = capsys.readouterr().out
        assert "Libraries: 1 (2 VIs)" in text
        assert "Classes: 1 (1 VIs)" in text
        assert "Total VIs: 3" in text

        assert run("structure", str(proj), "--json") == 0
        data = json.loads(capsys.readouterr().out)
        assert data["vi_count"] == 3
        assert data["vis"] == ["cls/m.vi", "lib/a.vi", "lib/b.vi"]

    def test_directory_scan_agrees_with_the_project_file(self, tmp_path: Path) -> None:
        from lvkit.structure import discover_project_structure

        proj = self._project(tmp_path)
        from_proj = structure_vi_paths(
            discover_structure_from_lvproj(proj, LibraryRoots())
        )
        from_dir = structure_vi_paths(
            discover_project_structure(tmp_path, LibraryRoots())
        )
        assert from_proj == from_dir


PROJ_20 = "20008000"
PROJ_82 = "8208000"
PROJ_90 = "9008000"


class TestAbsoluteItemUrls:
    def test_windows_drive_url_names_the_drive_path(self) -> None:
        proj = Path("C:/work/proj/P.lvproj")
        resolved = resolve_item_url(proj, "/D:/Shared/x.vi", PROJ_20, windows=True)
        assert resolved.as_posix() == "D:/Shared/x.vi"
        # Joining it onto the project folder is what built a non-existent path.
        assert str(PureWindowsPath("C:/work/proj") / "/D:/Shared/x.vi") == (
            "C:\\D:\\Shared\\x.vi"
        )

    def test_off_windows_a_drive_url_is_left_rooted(self) -> None:
        proj = Path("/work/proj/P.lvproj")
        resolved = resolve_item_url(proj, "/D:/Shared/x.vi", PROJ_20, windows=False)
        assert resolved.as_posix() == "/D:/Shared/x.vi"
        assert not resolved.exists()

    def test_vilib_alias_is_not_a_drive(self) -> None:
        proj = Path("/work/proj/P.lvproj")
        url = "/<vilib>/dep/Dep.vi"
        assert resolve_item_url(proj, url, PROJ_20, windows=True) == Path(url)


class TestItemUrlBase:
    """A project's item URLs are relative to the project FILE from LabVIEW 10.0,
    to the project folder in 8.2 (#273)."""

    def test_version_10_and_later_read_relative_to_the_project_file(self) -> None:
        proj = Path("/work/proj/P.lvproj")
        for version in (PROJ_20, "10008000", None):
            assert resolve_item_url(proj, "../Lib/x.vi", version) == Path(
                "/work/proj/Lib/x.vi"
            )

    def test_version_8_2_reads_relative_to_the_project_folder(self) -> None:
        proj = Path("/work/proj/P.lvproj")
        assert resolve_item_url(proj, "Lib/x.vi", PROJ_82) == Path(
            "/work/proj/Lib/x.vi"
        )

    def test_unmeasured_versions_take_the_reading_whose_file_exists(
        self, tmp_path: Path
    ) -> None:
        proj = tmp_path / "P.lvproj"
        (tmp_path / "Lib").mkdir()
        (tmp_path / "Lib" / "x.vi").write_bytes(b"")
        # Only the folder reading names a file.
        assert resolve_item_url(proj, "Lib/x.vi", PROJ_90) == tmp_path / "Lib" / "x.vi"
        # Only the file reading names a file.
        assert resolve_item_url(proj, "../P.lvproj", PROJ_90) == proj
        # Neither exists: the file reading.
        assert resolve_item_url(proj, "../none.vi", PROJ_90) == tmp_path / "none.vi"

    def test_project_members_resolve_by_the_project_version(
        self, tmp_path: Path
    ) -> None:
        from lvkit.structure import get_project_members, parse_lvproj

        (tmp_path / "Lib").mkdir()
        (tmp_path / "Lib" / "x.vi").write_bytes(b"")
        for version, url in ((PROJ_20, "../Lib/x.vi"), (PROJ_82, "Lib/x.vi")):
            proj = tmp_path / f"P{version}.lvproj"
            proj.write_text(
                f'<?xml version="1.0"?><Project LVVersion="{version}">'
                '<Item Name="My Computer" Type="My Computer">'
                f'<Item Name="x.vi" Type="VI" URL="{url}"/></Item></Project>',
                encoding="utf-8",
            )
            members = get_project_members(parse_lvproj(proj))
            assert [m.path for m in members] == [tmp_path / "Lib" / "x.vi"]
            assert [m.url for m in members] == [url]

    def test_corpus_projects_resolve_by_their_version(self) -> None:
        from lvkit.structure import get_project_vis, parse_lvproj

        icon_editor = SAMPLES_ROOT.joinpath("ni-labview-icon-editor")
        for proj_path, version in (
            (icon_editor / "lv_icon_editor.lvproj", PROJ_20),
            (EXAMPLE_LVPROJ, PROJ_82),
        ):
            if not proj_path.exists():
                pytest.skip(f"Sample not available: {proj_path}")
            project = parse_lvproj(proj_path)
            assert project.lv_version == version
            vis = get_project_vis(project)
            assert vis
            assert any(path.exists() for _, path in vis)
            if version == PROJ_20:
                # A library file (``/<vilib>/...``) is not part of the sample.
                own = [
                    path
                    for _, path in vis
                    if not is_symbolic_root(path.parts[1])
                ]
                assert own
                assert [path for path in own if not path.exists()] == []
