"""Line mapping through the actual CLI: the map names the VI's nodes by uid, joined
modules keep their origins, and a failed map never takes the module with it."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from lvkit import cli, pipeline
from lvkit.graph import InMemoryVIGraph
from lvkit.graph.models import PrimitiveNode, StructureNode, VINode
from lvkit.load_mode import LoadMode
from tests.samples import sample

_CORPUS = Path(__file__).parent / "corpus"
_VI = _CORPUS / "issues" / "149" / "SV Sample.vi"
_DIVIDE = _CORPUS / "migration" / "source-map" / "real64_divide.vi"
_CALLER = _CORPUS / "issues" / "29" / "Test LVKit" / "Lib2" / "Class" / "Test.vi"
_CLASS = _CORPUS / "issues" / "29" / "Test LVKit" / "Lib1" / "Class" / "Class.lvclass"
_OPENG = "OpenG/extracted/File Group 0/user.lib"
_OPENG_LLB = f"{_OPENG}/_OpenG.lib"


def _generate(
    monkeypatch: pytest.MonkeyPatch, source: Path, output: Path, *flags: str
) -> int:
    args = ["lvkit", "generate", str(source), "-o", str(output), "--no-auto-vilib"]
    monkeypatch.setattr(sys, "argv", args + list(flags))
    return cli.main()


def _map_of(module: Path) -> dict:
    return json.loads(module.with_suffix(".py.map.json").read_text(encoding="utf-8"))


def test_native_divide_maps_its_python_statement_to_the_vi_node(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain = tmp_path / "plain"
    mapped = tmp_path / "mapped"
    assert _generate(monkeypatch, _DIVIDE, plain) == 0
    assert _generate(monkeypatch, _DIVIDE, mapped, "--source-map") == 0
    module = next(mapped.rglob("real64_divide.py"))
    assert module.read_bytes() == next(plain.rglob("real64_divide.py")).read_bytes()
    assert not list(plain.rglob("*.map.json"))
    receipt = _map_of(module)
    assert receipt["vi"] == "tests/corpus/migration/source-map/real64_divide.vi"
    assert receipt["vi_sha256"] == (
        "e771ed6df3f9932513f423e1c55d7f1b616334be6f3e683651fcf6e0da38ad89"
    )
    assert receipt["python_sha256"] == hashlib.sha256(module.read_bytes()).hexdigest()
    assert receipt["spans"] == [
        {
            "line": 12,
            "end_line": 12,
            "origin": {"node": "#43", "structure": None, "frame": None},
        }
    ]
    line = module.read_text(encoding="utf-8").splitlines()[11]
    assert "numerator" in line and "denominator" in line


def test_source_map_matches_written_python_and_original_vi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outputs = {}
    for mode, flags in (("plain", []), ("mapped", ["--source-map"])):
        output = tmp_path / mode
        assert _generate(monkeypatch, _VI, output, *flags) == 0
        outputs[mode] = next(output.rglob("sv_sample.py"))

    plain, mapped = outputs["plain"], outputs["mapped"]
    assert mapped.read_bytes() == plain.read_bytes()
    assert not plain.with_suffix(".py.map.json").exists()
    receipt = _map_of(mapped)
    assert receipt["vi"].endswith("SV Sample.vi")
    assert receipt["vi_sha256"] == hashlib.sha256(_VI.read_bytes()).hexdigest()
    assert receipt["python_sha256"] == hashlib.sha256(mapped.read_bytes()).hexdigest()
    lines = mapped.read_text(encoding="utf-8").splitlines()
    by_node = {}
    for span in receipt["spans"]:
        origin = span["origin"]
        assert 1 <= span["line"] <= span["end_line"] <= len(lines)
        if origin["structure"] == "#442":
            by_node.setdefault(origin["node"], []).append(lines[span["line"] - 1])
    assert any("sv_samplelvlib_value = 1.5" in line for line in by_node["#1033"])
    for uid in ("#977", "#1112"):
        assert any(
            "= shared_variables_module.sv_samplelvlib_value" in line
            for line in by_node[uid]
        )


def test_spans_list_an_enclosing_statement_before_what_it_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = sample(f"{_OPENG_LLB}/lvdata/lvdata.llb/Get Data Name__ogtk.vi")
    assert (
        _generate(
            monkeypatch,
            source,
            tmp_path,
            "--source-map",
            "--userlib",
            str(sample(_OPENG)),
        )
        == 0
    )
    receipt = _map_of(next(tmp_path.rglob("get_data_name__ogtk.py")))
    assert (
        receipt["vi"] == "<userlib>/_OpenG.lib/lvdata/lvdata.llb/Get Data Name__ogtk.vi"
    )
    spans = receipt["spans"]
    assert [(s["line"], -s["end_line"]) for s in spans] == sorted(
        (s["line"], -s["end_line"]) for s in spans
    )
    case = {"node": "#128", "structure": None, "frame": None}
    assert {"line": 20, "end_line": 28, "origin": case} in spans
    inside = [s["origin"] for s in spans if s["origin"]["structure"] == "#128"]
    assert inside == [
        {"node": "#235", "structure": "#128", "frame": "0"},
        {"node": "#235", "structure": "#128", "frame": "0"},
        {"node": "#318", "structure": "#128", "frame": "0"},
    ]


def test_a_polymorphic_module_keeps_the_origins_of_its_variants(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = sample(f"{_OPENG_LLB}/string/string.llb/Trim Whitespace__ogtk.vi")
    userlib = str(sample(_OPENG))
    plain = tmp_path / "plain"
    mapped = tmp_path / "mapped"
    assert _generate(monkeypatch, source, plain, "--userlib", userlib) == 0
    assert (
        _generate(monkeypatch, source, mapped, "--source-map", "--userlib", userlib)
        == 0
    )
    module = next(mapped.rglob("trim_whitespace__ogtk.py"))
    assert (
        module.read_bytes()
        == next(plain.rglob("trim_whitespace__ogtk.py")).read_bytes()
    )
    receipt = _map_of(module)
    assert (
        receipt["vi"]
        == "<userlib>/_OpenG.lib/string/string.llb/Trim Whitespace__ogtk.vi"
    )
    string_llb = "<userlib>/_OpenG.lib/string/string.llb"
    named = {s["origin"].get("vi") for s in receipt["spans"]}
    assert named == {
        f"{string_llb}/Trim Whitespace (String)__ogtk.vi",
        f"{string_llb}/Trim Whitespace (String Array)__ogtk.vi",
    }
    lines = module.read_text(encoding="utf-8").splitlines()
    for span in receipt["spans"]:
        assert 1 <= span["line"] <= span["end_line"] <= len(lines)


def test_a_vim_module_of_saved_copies_is_mapped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = sample("JSONtext/Examples/Comments and Commas.vi")
    joined: list[tuple[str, bool, bool]] = []
    original = pipeline._generate_polymorphic_module  # noqa: SLF001

    def spy(wrapper_name: str, variants: list[str], *args: object, **kwargs: object):
        joined.append(
            (
                Path(wrapper_name).name,
                kwargs["function_names"] is not None,
                kwargs["source_map"] is not None,
            )
        )
        return original(wrapper_name, variants, *args, **kwargs)

    monkeypatch.setattr(pipeline, "_generate_polymorphic_module", spy)
    plain = tmp_path / "plain"
    mapped = tmp_path / "mapped"
    assert _generate(monkeypatch, source, plain) == 3
    joined.clear()
    assert _generate(monkeypatch, source, mapped, "--source-map") == 3
    assert joined == [("Find Multiple Items (as LVtype).vim", True, True)]
    module = next(mapped.rglob("find_multiple_items_as_lvtype_vim.py"))
    other = next(plain.rglob("find_multiple_items_as_lvtype_vim.py"))
    assert module.read_bytes() == other.read_bytes()
    receipt = _map_of(module)
    assert receipt["vi"] == "Find Multiple Items (as LVtype).vim"
    assert receipt["spans"]


def test_modules_written_from_a_files_data_have_no_map(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    glob = sample(
        "grpc-labview/tests/AutoTests/ClientCancellationTests/route_guide_server/"
        "Server Error Global.vi"
    )
    typedef = sample(
        "JKI-VI-Tester/source/JKI Reuse/"
        "Menu Launch Info - Cluster__jki_lib_application_control -- VI Tester.ctl"
    )
    for name, path in (("global", glob), ("class", _CLASS), ("typedef", typedef)):
        output = tmp_path / name
        _generate(monkeypatch, path, output, "--source-map")
        assert list(output.rglob("*.py")), name
        assert not list(output.rglob("*.map.json")), name


def _nodes_of_the_diagram(path: Path) -> dict[str, str]:
    graph = InMemoryVIGraph()
    key = graph.load_vi(path, LoadMode.MINIMAL)
    found = {}
    for uid in graph._get_vi_nodes(key):  # noqa: SLF001
        node = graph.get_graph_node(uid)
        if isinstance(node, (PrimitiveNode, StructureNode)) or (
            isinstance(node, VINode) and uid != key
        ):
            found["#" + uid.rsplit("::", 1)[-1]] = type(node).__name__
    return found


@pytest.mark.parametrize(
    "path", [_DIVIDE, _CALLER, _VI.parent.parent / "132" / "Run.vi"]
)
def test_every_function_subvi_and_structure_has_a_span_before_optimizing(
    path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("lvkit.codegen.builder.optimize_module", lambda module: module)
    _generate(monkeypatch, path, tmp_path, "--source-map")
    stem = path.stem.lower()
    receipt = _map_of(next(tmp_path.rglob(f"{stem}.py")))
    marked = {s["origin"]["node"] for s in receipt["spans"]}
    unmarked = {
        uid: kind
        for uid, kind in _nodes_of_the_diagram(path).items()
        if uid not in marked
    }
    assert unmarked == {}


def test_a_map_that_cannot_be_written_leaves_the_module_and_a_problem(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def unreadable(path: Path) -> str:
        raise PermissionError(13, "access denied", path)

    monkeypatch.setattr("lvkit.codegen.source_map.sha256_file", unreadable)
    assert _generate(monkeypatch, _DIVIDE, tmp_path, "--source-map") == 3
    assert next(tmp_path.rglob("real64_divide.py")).is_file()
    assert not list(tmp_path.rglob("*.map.json"))
    assert not list(tmp_path.rglob("*.error.py"))
    assert "could not hash the VI for its source map" in capsys.readouterr().err
