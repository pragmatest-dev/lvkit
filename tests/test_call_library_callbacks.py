"""A Call Library Function Node's callback names and its ``paramInfo`` rows' stored
flag are read by the parser and ride into the graph node's ``ext_func``."""

from __future__ import annotations

from pathlib import Path

from lvkit.graph import InMemoryVIGraph
from lvkit.parser.extfunc_prototype import ExtFuncCall
from tests.test_ext_func_terminals import _BD_XML, _MAIN_XML

_FUNC_TD = "<funcTD>1D</funcTD>"


def _row(flag: str | None) -> str:
    tag = "" if flag is None else f"<Tag0000>{flag}</Tag0000>"
    return (
        f'<SL__arrayElement class="ExtFuncParam">{tag}<activeDiag /></SL__arrayElement>'
    )


def _call(tmp_path: Path, after_func_td: str) -> ExtFuncCall:
    bd = _BD_XML.replace(_FUNC_TD, _FUNC_TD + after_func_td)
    assert bd != _BD_XML
    (tmp_path / "Clfn_BDHb.xml").write_text(bd, encoding="utf-8")
    (tmp_path / "Clfn.xml").write_text(
        _MAIN_XML.format(return_label=""), encoding="utf-8"
    )
    graph = InMemoryVIGraph()
    graph.load_vi(tmp_path / "Clfn_BDHb.xml")
    vi_name = graph.list_vis()[0]
    call = graph._graph.nodes[f"{vi_name}::20"]["node"].ext_func  # noqa: SLF001
    assert call is not None
    return call


def test_empty_callbacks_read_as_empty_names(tmp_path: Path) -> None:
    call = _call(tmp_path, "<reserveCB /><unreserveCB /><abortCB />")
    assert (call.reserve_callback, call.unreserve_callback, call.abort_callback) == (
        "",
        "",
        "",
    )


def test_a_node_with_no_callback_elements_has_none(tmp_path: Path) -> None:
    call = _call(tmp_path, " ")
    assert (call.reserve_callback, call.unreserve_callback, call.abort_callback) == (
        "",
        "",
        "",
    )


def test_a_stored_callback_name_is_read_the_way_a_node_name_is(
    tmp_path: Path,
) -> None:
    call = _call(
        tmp_path,
        '<reserveCB>"MyReserve"</reserveCB><unreserveCB /><abortCB>"MyAbort"</abortCB>',
    )
    assert call.reserve_callback == "MyReserve"
    assert call.unreserve_callback == ""
    assert call.abort_callback == "MyAbort"


def test_the_stored_flag_of_each_param_row_is_kept_in_file_order(
    tmp_path: Path,
) -> None:
    rows = _row("00") + _row("00") + _row("01")
    call = _call(tmp_path, f'<paramInfo elements="3">{rows}</paramInfo>')
    assert call.row_stored_flag_0 == (False, False, True)


def test_a_param_row_with_no_flag_reads_false(tmp_path: Path) -> None:
    rows = _row(None) + _row("01")
    call = _call(tmp_path, f'<paramInfo elements="2">{rows}</paramInfo>')
    assert call.row_stored_flag_0 == (False, True)


def test_a_node_with_no_param_info_has_an_empty_tuple(tmp_path: Path) -> None:
    assert _call(tmp_path, " ").row_stored_flag_0 == ()


def test_the_node_keeps_its_prototype_and_rows(tmp_path: Path) -> None:
    rows = _row("00") + _row("00") + _row("01")
    call = _call(tmp_path, f'<paramInfo elements="3">{rows}</paramInfo>')
    assert call.function == "DoWork"
    assert call.calling_convention == "stdcall"
    assert len(call.row_terminal_ids) == 3
