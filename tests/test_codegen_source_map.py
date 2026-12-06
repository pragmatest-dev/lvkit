"""Line mapping through the actual CLI, including nodes whose guards merge."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from lvkit import cli

_VI = Path(__file__).parent / "corpus" / "issues" / "149" / "SV Sample.vi"
_DIVIDE = (
    Path(__file__).parent / "corpus" / "migration" / "source-map" / "real64_divide.vi"
)


def test_native_divide_maps_its_python_statement_to_the_vi_node(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "lvkit",
            "generate",
            str(_DIVIDE),
            "-o",
            str(tmp_path),
            "--source-map",
            "--no-auto-vilib",
        ],
    )
    assert cli.main() == 0
    module = next(tmp_path.rglob("real64_divide.py"))
    sidecar = module.with_suffix(".py.map.json")
    receipt = json.loads(sidecar.read_text(encoding="utf-8"))
    assert receipt["vi_sha256"] == (
        "e771ed6df3f9932513f423e1c55d7f1b616334be6f3e683651fcf6e0da38ad89"
    )
    (span,) = receipt["spans"]
    assert span["origin"] == {"node_uid": "43", "parent_uid": None, "frame": None}
    line = module.read_text(encoding="utf-8").splitlines()[span["line"] - 1]
    assert "numerator" in line and "denominator" in line

    def unreadable(path: Path) -> str:
        raise PermissionError(13, "access denied", path)

    monkeypatch.setattr("lvkit.pipeline.sha256_file", unreadable)
    assert cli.main() == 3
    assert not list(tmp_path.rglob("*.py.map.json"))


def test_source_map_matches_written_python_and_original_vi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outputs = {}
    for mode, flags in (("plain", []), ("mapped", ["--source-map"])):
        output = tmp_path / mode
        args = ["lvkit", "generate", str(_VI), "-o", str(output), "--no-auto-vilib"]
        monkeypatch.setattr(sys, "argv", args + flags)
        assert cli.main() == 0
        outputs[mode] = next(output.rglob("sv_sample.py"))

    plain, mapped = outputs["plain"], outputs["mapped"]
    assert mapped.read_bytes() == plain.read_bytes()
    assert not plain.with_suffix(".py.map.json").exists()
    sidecar = mapped.with_suffix(".py.map.json")
    receipt = json.loads(sidecar.read_text(encoding="utf-8"))
    assert receipt["vi"].endswith("SV Sample.vi")
    assert receipt["vi_sha256"] == hashlib.sha256(_VI.read_bytes()).hexdigest()
    assert receipt["python_sha256"] == hashlib.sha256(mapped.read_bytes()).hexdigest()
    lines = mapped.read_text(encoding="utf-8").splitlines()
    by_node = {}
    for span in receipt["spans"]:
        origin = span["origin"]
        assert 1 <= span["line"] <= span["end_line"] <= len(lines)
        if origin["parent_uid"] == "442":
            by_node.setdefault(origin["node_uid"], []).append(lines[span["line"] - 1])
    assert any("sv_samplelvlib_value = 1.5" in line for line in by_node["1033"])
    for uid in ("977", "1112"):
        assert any(
            "= shared_variables_module.sv_samplelvlib_value" in line
            for line in by_node[uid]
        )
