"""A VI's description (``STRG`` / ``DSTM``) read from the VI's main XML.

pylabview writes a one-line string as the ``String`` element's text and a
string of several lines as one ``Chunk`` child per line, with the line ending
named in ``EOLN``; a piece it could not decode is ``Storage="hex"``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.parser.metadata import parse_vi_metadata


def _vi_xml(tmp_path: Path, block: str, string: str) -> Path:
    path = tmp_path / "Example.xml"
    path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<RSRC Type="LVIN"><LVSR><Section Index="0" Name="Example.vi"/></LVSR>'
        f'<{block}><Section Index="0" Format="inline">{string}</Section></{block}>'
        "</RSRC>",
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("block", ["STRG", "DSTM"])
def test_one_line_description(tmp_path: Path, block: str) -> None:
    path = _vi_xml(tmp_path, block, "<String>Adds two numbers.</String>")
    assert parse_vi_metadata(path)["description"] == "Adds two numbers."


def test_description_of_several_lines_joins_its_chunks(tmp_path: Path) -> None:
    string = (
        '<String EOLN="LF"><Chunk>&lt;B&gt;Data Changed&lt;/B&gt;</Chunk>'
        "<Chunk>Outputs True when the data changed.</Chunk><Chunk></Chunk></String>"
    )
    path = _vi_xml(tmp_path, "STRG", string)
    assert parse_vi_metadata(path)["description"] == (
        "<B>Data Changed</B>\nOutputs True when the data changed.\n"
    )


def test_description_line_ending_crlf(tmp_path: Path) -> None:
    string = '<String EOLN="CRLF"><Chunk>first</Chunk><Chunk>second</Chunk></String>'
    path = _vi_xml(tmp_path, "STRG", string)
    assert parse_vi_metadata(path)["description"] == "first\r\nsecond"


def test_description_hex_chunk_is_decoded(tmp_path: Path) -> None:
    string = (
        '<String EOLN="LF"><Chunk>caf</Chunk>'
        '<Chunk Storage="hex">6F6B</Chunk></String>'
    )
    path = _vi_xml(tmp_path, "STRG", string)
    assert parse_vi_metadata(path)["description"] == "caf\nok"


def test_no_description(tmp_path: Path) -> None:
    path = _vi_xml(tmp_path, "STRG", "<String/>")
    assert "description" not in parse_vi_metadata(path)
