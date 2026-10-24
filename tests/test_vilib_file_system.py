"""vi.lib file-system VIs: Check if File or Folder Exists, Get File Extension,
Create Directory Recursive, Recursive File List.

Each connector-pane index below is the one the corpus callers wire (for example
Find Item in PPL.vi wires Check if File or Folder Exists at 11 / 8 in and 2 / 3 / 0
out; Read Glyphs from File.vi builds a file name from Get File Extension outputs
1 and 2). A call is generated from those indices and its Python is run.
"""

from __future__ import annotations

from pathlib import Path

from lvkit.graph.netlist import build_netlist_from_graph
from lvkit.graph.render_lvnet import render_lvnet
from tests.vilib_call import call_graph, generate_call

_UTILITY = ["<vilib>", "Utility", "libraryn.llb"]


def _lvnet(tmp_path: Path, vi: str, inputs: dict, outputs: dict) -> str:
    graph, name = call_graph(tmp_path, [*_UTILITY, vi], inputs, outputs)
    return render_lvnet(build_netlist_from_graph(graph, name), verbose=True)


def test_check_if_file_or_folder_exists(tmp_path: Path) -> None:
    present = tmp_path / "a.txt"
    present.write_text("x")
    call = generate_call(
        "Check if File or Folder Exists.vi",
        {11: ("path", "Path")},
        {2: ("exists", "Boolean"), 3: ("dup", "Path")},
    )
    result = call.function(present)
    assert result.exists is True
    assert result.dup == present
    assert call.function(tmp_path / "missing").exists is False
    assert call.function(tmp_path).exists is True
    assert call.function("").exists is True


def test_check_if_file_or_folder_exists_pane(tmp_path: Path) -> None:
    text = _lvnet(
        tmp_path,
        "Check if File or Folder Exists.vi",
        {11: "Path", 8: "Cluster"},
        {2: "Boolean", 3: "Path", 0: "Cluster"},
    )
    assert "in   11 : Path    default" in text
    assert "out  2  : TF" in text
    assert "out  3  : Path" in text


def test_get_file_extension() -> None:
    call = generate_call(
        "Get File Extension.vi",
        {11: ("file", "Path")},
        {
            1: ("name", "String"),
            2: ("lower", "String"),
            3: ("dup", "Path"),
            4: ("unmodified", "String"),
        },
    )
    result = call.function(Path("/data/Photo.Final.PNG"))
    assert (result.name, result.lower, result.unmodified) == (
        "Photo.Final",
        "png",
        "PNG",
    )
    assert result.dup == Path("/data/Photo.Final.PNG")
    plain = call.function("C:\\data\\README")
    assert (plain.name, plain.lower, plain.unmodified) == ("README", "", "")


def test_get_file_extension_pane(tmp_path: Path) -> None:
    text = _lvnet(
        tmp_path,
        "Get File Extension.vi",
        {11: "Path", 8: "Cluster"},
        {1: "String", 2: "String", 3: "Path", 4: "String", 0: "Cluster"},
    )
    for line in ("out  1  : String", "out  2  : String", "out  4  : String"):
        assert line in text


def test_create_directory_recursive(tmp_path: Path) -> None:
    call = generate_call(
        "Create Directory Recursive.vi",
        {7: ("directory", "Path")},
        {2: ("created", "Path[]"), 3: ("copy", "Path")},
    )
    (tmp_path / "a").mkdir()
    target = tmp_path / "a" / "b" / "c"
    result = call.function(target)
    assert target.is_dir()
    assert result.copy == target
    assert result.created == [tmp_path / "a" / "b", target]
    assert call.function(target).created == []


def test_recursive_file_list(tmp_path: Path) -> None:
    (tmp_path / "sub" / "deep").mkdir(parents=True)
    (tmp_path / "skip").mkdir()
    (tmp_path / "top.vi").write_text("")
    (tmp_path / "top.txt").write_text("")
    (tmp_path / "sub" / "inner.vi").write_text("")
    (tmp_path / "sub" / "deep" / "leaf.vi").write_text("")
    (tmp_path / "skip" / "hidden.vi").write_text("")
    call = generate_call(
        "Recursive File List.vi",
        {11: ("folder", "Path"), 6: ("pattern", "String"), 4: ("exclude", "String[]")},
        {
            1: ("count", "NumInt32"),
            2: ("files", "Path[]"),
            3: ("dup", "Path"),
            5: ("folders", "Path[]"),
        },
    )
    result = call.function(tmp_path, "*.vi", ["SKIP"])
    assert result.files == [
        tmp_path / "top.vi",
        tmp_path / "sub" / "inner.vi",
        tmp_path / "sub" / "deep" / "leaf.vi",
    ]
    assert result.count == 3
    assert result.folders == [tmp_path / "sub", tmp_path / "sub" / "deep"]
    assert result.dup == tmp_path
    everything = call.function(tmp_path, "", [])
    assert everything.count == 5
    assert tmp_path / "skip" in everything.folders


def test_recursive_file_list_pane(tmp_path: Path) -> None:
    text = _lvnet(
        tmp_path,
        "Recursive File List.vi",
        {11: "Path", 8: "Cluster", 6: "String"},
        {1: "NumInt32", 3: "Path", 0: "Cluster"},
    )
    assert "in   6  : String  default" in text
    assert "out  1  : I32" in text
