"""Line mapping through the actual CLI, including nodes whose guards merge."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from lvkit import cli

_VI = Path(__file__).parent / "corpus" / "issues" / "149" / "SV Sample.vi"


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
