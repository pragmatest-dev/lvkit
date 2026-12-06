"""The ``vi`` line's ``text-encoding`` (spec §2): verbose text names the encoding
the VI's strings were decoded with, a language-0 file by the reading machine's
encoding (pinned here by ``LVKIT_TEXT_ENCODING``) and a non-zero language by the
fixed table; the reader gives it back unchanged and terse text omits it."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_models import NetlistModule
from tests.structure_diagrams import TYPES, main_xml, root_diagram


def _module(tmp_path: Path, language: int) -> NetlistModule:
    vers = (
        '<vers><Section Index="4" Format="inline"><Version Major="25" Minor="3" '
        f'Bugfix="0" Stage="release" Build="2" Language="{language}" Info="" '
        'Comment="" /></Section></vers>'
    )
    (tmp_path / "T.xml").write_text(
        main_xml(TYPES).replace("</RSRC>", vers + "</RSRC>"), encoding="utf-8"
    )
    bd = tmp_path / "T_BDHb.xml"
    bd.write_text(root_diagram([], [], []), encoding="utf-8")
    graph = InMemoryVIGraph()
    graph.load_vi(bd)
    return build_netlist_from_graph(graph, graph.list_vis()[0])


@pytest.mark.parametrize("encoding", ["cp1252", "cp932"])
def test_a_language_0_file_names_the_encoding_the_machine_decodes_it_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, encoding: str
) -> None:
    monkeypatch.setenv("LVKIT_TEXT_ENCODING", encoding)
    module = _module(tmp_path, 0)
    text = render_lvnet(module, display_name="T.vi", verbose=True)
    assert text.splitlines()[0] == (
        f"vi 'T.vi' with (language=0, text-encoding=\"{encoding}\"):"
    )
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert (rebuilt.language, rebuilt.text_encoding) == (0, encoding)
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == text


def test_a_non_zero_language_names_the_encoding_its_table_row_gives(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LVKIT_TEXT_ENCODING", raising=False)
    module = _module(tmp_path, 14)
    text = render_lvnet(module, display_name="T.vi", verbose=True)
    assert text.splitlines()[0] == (
        "vi 'T.vi' with (language=14, text-encoding=\"cp932\"):"
    )
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert (rebuilt.language, rebuilt.text_encoding) == (14, "cp932")


def test_terse_text_does_not_name_the_encoding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LVKIT_TEXT_ENCODING", "cp1252")
    text = render_lvnet(_module(tmp_path, 0), display_name="T.vi", verbose=False)
    assert text.splitlines()[0] == "vi 'T.vi':"
