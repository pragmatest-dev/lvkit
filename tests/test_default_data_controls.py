"""A control with no ``DefaultData`` takes its default from the VI's default
data: the control's ``tdOffset`` plus the ``TM80`` ``IndexShift`` names its
``DataFill``. The VI is a tiny front panel written as heap XML, run through the
parser, graph, describe, lvnet (terse and verbose) and JSON."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.diff import diff_uid
from lvkit.graph.netlist import build_netlist_from_graph
from lvkit.graph.netlist_json import netlist_to_dict
from tests.structure_diagrams import Views, root_diagram, srn
from tests.test_default_data_values import (
    ARRAY,
    BOOL,
    ENUM,
    I32,
    REFNUM_CLUSTER,
    STR,
    _data,
    _front_panel,
    _generate,
    _indicator,
    _load,
)

_EMPTY_ARRAY = "<SpecialDSTMCluster><Array><dim>0</dim></Array></SpecialDSTMCluster>"


def _control_vi(
    folder: Path,
    extra: str,
    slots: list[tuple[str, str | None]],
    version: tuple[int, int] | None = None,
) -> Views:
    """A VI with one array control ``indices`` on the connector pane, carrying
    ``extra`` (its ``tdOffset`` or its ``DefaultData``), saved by LabVIEW
    ``version``."""
    folder.mkdir()
    fp = _front_panel(
        _indicator(30, "indices", ARRAY, "indArr", extra, indicator=False), {0: 30}
    )
    xml = root_diagram(
        [],
        [
            srn(
                800,
                [
                    '<SL__arrayElement class="fPTerm" uid="5030">'
                    '<dco uid="30"/></SL__arrayElement>'
                ],
            )
        ],
        [],
    )
    return _load(folder, xml, slots, fp, version)


def test_a_control_with_no_default_takes_it_from_the_default_data(
    tmp_path: Path,
) -> None:
    from_fill = _control_vi(
        tmp_path / "fill", "<tdOffset>0</tdOffset>", [("empty array", _EMPTY_ARRAY)]
    )
    from_default_data = _control_vi(
        tmp_path / "saved",
        f'<DefaultData>"{_data(bytes(4))}"</DefaultData>',
        [("empty array", _EMPTY_ARRAY)],
    )
    assert "  indices: [I32]" in from_fill.describe.splitlines()
    assert from_fill.describe == from_default_data.describe
    assert from_fill.terse == from_default_data.terse
    assert from_fill.lvnet == from_default_data.lvnet
    assert {**from_fill.json, "vi": ""} == {**from_default_data.json, "vi": ""}
    # JSON: a default equal to the type's is null, with the field true
    terminal = from_fill.json["connector_pane"]["terminals"][0]
    assert (terminal["default"], terminal["default_is_type_default"]) == (None, True)
    # a default equal to the type's is not written
    assert "    in   indices : [I32] @0" in from_fill.lvnet.splitlines()
    assert "    in   indices : [I32] @0" in from_fill.terse.splitlines()


def test_a_control_whose_slot_holds_its_default_keeps_no_default(
    tmp_path: Path,
) -> None:
    views = _control_vi(
        tmp_path / "none", "<tdOffset>0</tdOffset>", [("array default", None)]
    )
    assert "  indices: [I32] = " not in views.describe
    assert views.json["connector_pane"]["terminals"][0]["default"] is None
    assert "default" not in views.terse


def test_a_control_of_a_vi_saved_before_8_6_reads_its_default_data(
    tmp_path: Path,
) -> None:
    """An 8.2 / 8.5 control's ``tdOffset`` names its value, as in 8.6 and later,
    so every version reads the same default."""
    slots = [("empty array", _EMPTY_ARRAY)]
    offset = "<tdOffset>0</tdOffset>"
    saved_8_5 = _control_vi(tmp_path / "v85", offset, slots, version=(8, 5))
    saved_8_6 = _control_vi(tmp_path / "v86", offset, slots, version=(8, 6))
    saved_9_0 = _control_vi(tmp_path / "v90", offset, slots, version=(9, 0))
    for views in (saved_8_5, saved_8_6):
        terminal = views.json["connector_pane"]["terminals"][0]
        assert (terminal["default"], terminal["default_is_type_default"]) == (
            None,
            True,
        )
    # describe writes no default equal to the type's
    assert "  indices: [I32]" in saved_8_5.describe.splitlines()
    assert saved_8_5.describe == saved_8_6.describe == saved_9_0.describe


def test_an_indicator_with_no_heap_default_holds_its_types_default(
    tmp_path: Path,
) -> None:
    """A VI saved by LabVIEW 10 or later (no ``tdOffset``) stores a control's
    ``DefaultData`` only when it differs from the type's, so a control without one
    holds the type's default in every view, the same as one that stores it."""
    bare = _control_vi(tmp_path / "bare", "", [("empty array", _EMPTY_ARRAY)])
    saved = _control_vi(
        tmp_path / "saved",
        f'<DefaultData>"{_data(bytes(4))}"</DefaultData>',
        [("empty array", _EMPTY_ARRAY)],
    )
    assert "  indices: [I32]" in bare.describe.splitlines()
    assert bare.describe == saved.describe
    assert bare.lvnet == saved.lvnet
    assert {**bare.json, "vi": ""} == {**saved.json, "vi": ""}
    terminal = bare.json["connector_pane"]["terminals"][0]
    assert (terminal["default"], terminal["default_is_type_default"]) == (None, True)
    assert "    in   indices : [I32] @0" in bare.lvnet.splitlines()


def _flag_vi(
    folder: Path,
    extra: str,
    version: tuple[int, int] | None,
    slots: list[tuple[str, str | None]] | None = None,
) -> Views:
    """A VI with one Boolean control ``flag`` on the connector pane, carrying
    ``extra`` (its ``tdOffset`` or its ``DefaultData``), saved by LabVIEW
    ``version``."""
    folder.mkdir()
    fp = _front_panel(
        _indicator(30, "flag", BOOL, "stdBool", extra, indicator=False), {0: 30}
    )
    xml = root_diagram(
        [],
        [
            srn(
                800,
                [
                    '<SL__arrayElement class="fPTerm" uid="5030">'
                    '<dco uid="30"/></SL__arrayElement>'
                ],
            )
        ],
        [],
    )
    return _load(folder, xml, slots, fp, version)


def test_a_boolean_with_no_saved_default_reads_false_in_every_view(
    tmp_path: Path,
) -> None:
    bare = _flag_vi(tmp_path / "bare", "", (10, 0))
    assert "  flag: TF" in bare.describe.splitlines()
    terminal = bare.json["connector_pane"]["terminals"][0]
    assert (terminal["default"], terminal["default_is_type_default"]) == (None, True)
    # lvnet writes no default equal to the data type's default
    assert "    in   flag : TF @0" in bare.lvnet.splitlines()
    assert "    in   flag : TF @0" in bare.terse.splitlines()
    saved_false = _flag_vi(
        tmp_path / "false", f'<DefaultData>"{_data(bytes(1))}"</DefaultData>', (10, 0)
    )
    assert bare.describe == saved_false.describe
    assert bare.lvnet == saved_false.lvnet
    assert {**bare.json, "vi": ""} == {**saved_false.json, "vi": ""}
    _, source, gaps = _generate(bare)
    assert gaps == []
    assert "flag: bool" in source


def test_the_diff_compares_a_type_default_with_a_saved_default(
    tmp_path: Path,
) -> None:
    bare = _flag_vi(tmp_path / "bare", "", (10, 0))
    saved_true = _flag_vi(
        tmp_path / "true", f'<DefaultData>"{_data(bytes([1]))}"</DefaultData>', (10, 0)
    )
    changes = diff_uid(bare.graph, saved_true.graph, bare.vi, saved_true.vi).changes
    assert [(c.kind, c.label, c.detail) for c in changes] == [
        ("connector_pane", "input flag", "default False → default True")
    ]


def test_a_boolean_of_a_vi_saved_before_8_6_reads_its_wrapped_value(
    tmp_path: Path,
) -> None:
    """An 8.x control's ``DataFill`` is a one-field ``SpecialDSTMCluster`` around
    its value (JKI VI Tester ``Build VI Tester Project Provider.vi``, 8.2:
    ``tdOffset`` 07 holds ``<Boolean>1</Boolean>``, the 17.0 save's default)."""
    old = _flag_vi(
        tmp_path / "old",
        "<tdOffset>0</tdOffset>",
        (8, 2),
        [("bool", "<SpecialDSTMCluster><Boolean>1</Boolean></SpecialDSTMCluster>")],
    )
    terminal = old.json["connector_pane"]["terminals"][0]
    assert (terminal["default"], terminal["default_is_type_default"]) == (
        True,
        False,
    )
    assert "  flag: TF = True" in old.describe.splitlines()


def test_a_control_of_a_vi_saved_before_8_6_with_no_td_offset_stays_unknown(
    tmp_path: Path,
) -> None:
    """With neither a ``tdOffset`` nor a ``DefaultData`` an 8.x control's default
    is not known (no 8.x example holds its type's then)."""
    old = _flag_vi(tmp_path / "old", "", (8, 5))
    terminal = old.json["connector_pane"]["terminals"][0]
    assert (terminal["default"], terminal["default_is_type_default"]) == (
        None,
        False,
    )
    assert "  flag: TF = " not in old.describe


def _typed_vi(
    folder: Path, type_id: int, ddo_class: str, version: tuple[int, int] | None
) -> Views:
    """A VI with one control ``value`` of ``type_id`` that saves no default."""
    folder.mkdir()
    fp = _front_panel(
        _indicator(30, "value", type_id, ddo_class, "", indicator=False), {0: 30}
    )
    xml = root_diagram(
        [],
        [
            srn(
                800,
                [
                    '<SL__arrayElement class="fPTerm" uid="5030">'
                    '<dco uid="30"/></SL__arrayElement>'
                ],
            )
        ],
        [],
    )
    return _load(folder, xml, [("slot", None)], fp, version)


def test_a_cluster_of_refnums_with_no_saved_default_has_none_in_every_view(
    tmp_path: Path,
) -> None:
    """A reference is never saved, so a cluster holding two has no literal value:
    describe and lvnet write no default and JSON is null with the field false."""
    views = _typed_vi(tmp_path / "refs", REFNUM_CLUSTER, "stdClust", (10, 0))
    assert not any(
        " = " in line for line in views.describe.splitlines() if "value" in line
    )
    assert "default" not in views.lvnet
    assert "default" not in views.terse
    terminal = views.json["connector_pane"]["terminals"][0]
    assert (terminal["default"], terminal["default_is_type_default"]) == (None, False)


def test_an_enum_at_its_first_item_with_no_saved_default_holds_the_type_default(
    tmp_path: Path,
) -> None:
    views = _typed_vi(tmp_path / "enum", ENUM, "stdEnum", (10, 0))
    assert "default" not in views.lvnet
    assert "default" not in views.terse
    assert "  value: enum{first, second}" in views.describe.splitlines()
    terminal = views.json["connector_pane"]["terminals"][0]
    assert (terminal["default"], terminal["default_is_type_default"]) == (None, True)


def test_a_vi_with_no_data_space_does_not_claim_the_type_default(
    tmp_path: Path,
) -> None:
    """With no main XML the VI's version is not known, so a control with no saved
    default holds an unknown default: JSON is null with the field false."""
    tmp_path.mkdir(exist_ok=True)
    fp = _front_panel(
        _indicator(30, "flag", BOOL, "stdBool", "", indicator=False), {0: 30}
    )
    xml = root_diagram(
        [],
        [
            srn(
                800,
                [
                    '<SL__arrayElement class="fPTerm" uid="5030">'
                    '<dco uid="30"/></SL__arrayElement>'
                ],
            )
        ],
        [],
    )
    (tmp_path / "T_BDHb.xml").write_text(xml, encoding="utf-8")
    (tmp_path / "T_FPHb.xml").write_text(fp, encoding="utf-8")
    graph = InMemoryVIGraph()
    graph.load_vi(tmp_path / "T_BDHb.xml")
    module = build_netlist_from_graph(graph, graph.list_vis()[0])
    terminal = netlist_to_dict(module, verbose=True)["connector_pane"]["terminals"][0]
    assert (terminal["default"], terminal["default_is_type_default"]) == (None, False)


def test_the_diff_writes_an_unreadable_default_as_a_question_mark(
    tmp_path: Path,
) -> None:
    """A default lvkit cannot read on one side is written ``?``, the word lvnet
    uses for it, and a change is not dropped."""
    unread = _flag_vi(tmp_path / "old", "", (8, 5))
    saved_true = _flag_vi(
        tmp_path / "true", f'<DefaultData>"{_data(bytes([1]))}"</DefaultData>', (10, 0)
    )
    forward = diff_uid(unread.graph, saved_true.graph, unread.vi, saved_true.vi)
    backward = diff_uid(saved_true.graph, unread.graph, saved_true.vi, unread.vi)
    assert [c.detail for c in forward.changes] == ["default ? → default True"]
    assert [c.detail for c in backward.changes] == ["default True → default ?"]
    same = diff_uid(unread.graph, unread.graph, unread.vi, unread.vi)
    assert same.changes == []


@pytest.mark.parametrize(
    ("type_id", "ddo", "data", "line", "value", "lvnet"),
    [
        (I32, "stdNum", bytes([0, 0, 0, 7]), "  x: I32 = 7", 7, "default 7"),
        (
            STR,
            "stdString",
            bytes([0, 0, 0, 3]) + b"abc",
            '  x: String = "abc"',
            "abc",
            'default "abc"',
        ),
    ],
)
def test_a_pane_default_reads_as_its_value_in_describe(
    tmp_path: Path,
    type_id: int,
    ddo: str,
    data: bytes,
    line: str,
    value: object,
    lvnet: str,
) -> None:
    """A connector-pane control saved with a default: describe writes the value
    lvnet and JSON write (``= 7``, ``= "abc"``), never the stored text (``"7"``,
    ``"'abc'"``)."""
    (tmp_path / "v").mkdir()
    fp = _front_panel(
        _indicator(
            30,
            "x",
            type_id,
            ddo,
            f'<DefaultData>"{_data(data)}"</DefaultData>',
            indicator=False,
        ),
        {0: 30},
    )
    xml = root_diagram(
        [],
        [
            srn(
                800,
                [
                    '<SL__arrayElement class="fPTerm" uid="5030">'
                    '<dco uid="30"/></SL__arrayElement>'
                ],
            )
        ],
        [],
    )
    views = _load(tmp_path / "v", xml, None, fp, (10, 0))
    assert line in views.describe.splitlines()
    terminal = views.json["connector_pane"]["terminals"][0]
    assert (terminal["default"], terminal["default_is_type_default"]) == (value, False)
    assert lvnet in views.lvnet
