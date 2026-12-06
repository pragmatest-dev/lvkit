"""A VI saved by an older LabVIEW keeps a control's label in a numbered text
record (``<textRec>2</textRec>`` in the heap, the text in ``T_TRec2.bin``); the
control is named by that text in every view."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.describe import describe_vi
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_json import netlist_to_dict
from lvkit.parser.text_records import read_text_record
from tests.structure_diagrams import fp_terminal, main_xml, root_diagram, srn
from tests.test_fp_diff import _control, _fp_xml


def _record(text: str) -> bytes:
    raw = text.encode("latin-1")
    return b"\x00" * 72 + struct.pack(">I", len(raw)) + raw


def _load(tmp_path: Path, label_xml: str, *, with_record: bool = True):
    control = _control(30, "x", 1, "(10, 20, 30, 120)")
    inline = '<textRec class="textHair"><text>"x"</text></textRec>'
    assert inline in control
    (tmp_path / "T.xml").write_text(
        main_xml(['<TypeDesc Type="Boolean" />', '<TypeDesc Type="NumInt32" />']),
        encoding="utf-8",
    )
    (tmp_path / "T_FPHb.xml").write_text(
        _fp_xml(control.replace(inline, label_xml)), encoding="utf-8"
    )
    if with_record:
        (tmp_path / "T_TRec2.bin").write_bytes(_record("Remove temp files"))
    bd = tmp_path / "T_BDHb.xml"
    bd.write_text(
        root_diagram([], [srn(800, [fp_terminal(5030, 30)])], []), encoding="utf-8"
    )
    graph = InMemoryVIGraph()
    graph.load_vi(bd)
    return graph, graph.list_vis()[0]


def test_a_label_in_a_text_record_names_the_control(tmp_path: Path) -> None:
    graph, vi = _load(tmp_path, "<textRec>2</textRec>")
    assert "Remove temp files" in describe_vi(graph, vi)
    assert "control_30" not in describe_vi(graph, vi)
    module = build_netlist_from_graph(graph, vi)
    assert "Remove temp files" in render_lvnet(
        module, display_name="T.vi", verbose=True
    )
    assert "Remove temp files" in str(netlist_to_dict(module, verbose=True))


def test_a_label_whose_record_is_missing_stays_unnamed(tmp_path: Path) -> None:
    graph, vi = _load(tmp_path, "<textRec>2</textRec>", with_record=False)
    assert "Remove temp files" not in describe_vi(graph, vi)


def test_a_record_is_decoded_with_the_vi_text_encoding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A Windows-1252 save: 0x93 / 0x94 are curly quotes there, C1 controls in
    # Latin-1.
    monkeypatch.setenv("LVKIT_TEXT_ENCODING", "cp1252")
    heap = tmp_path / "T_FPHb.xml"
    raw = b"\x93raw\x94 gain"
    (tmp_path / "T_TRec2.bin").write_bytes(
        b"\x00" * 72 + struct.pack(">I", len(raw)) + raw
    )
    assert read_text_record(heap, 2) == "“raw” gain"
