"""A generic VI Server reference (``RefType="LVObjCtl"``) names its class by the
number in ``CtlFlags``: 1 Application, 2 VI, 3 to 56 NI's Class ID table, any other
number the row ``vi_server_classes.json`` gives it, else no class and the number
as ``class_id`` (``labview-binary-format.md``, ``netlist-language.md`` section 10.2)."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from lvkit.parser.type_mapping import parse_vctp_types
from lvkit.vi_server_classes import class_number, class_of


def _types(tmp_path: Path, body: str):
    xml = textwrap.dedent(f"""\
        <?xml version="1.0" encoding="UTF-8"?>
        <RSRC><VCTP><Section>
        {body}
        </Section></VCTP></RSRC>
    """)
    path = tmp_path / "refnum.xml"
    path.write_text(xml, encoding="utf-8")
    return parse_vctp_types(path)


@pytest.mark.parametrize(
    ("flags", "name"),
    [
        ("0x0001", "Application"),
        ("0x0002", "VI"),
        ("0x0008", "Boolean"),  # NI Class ID table
        ("0x002E", "MCListbox"),
        ("0x0038", "ConPane"),
        ("0x0049", "Project"),  # exact match, 71 of 71 rows
        ("0x004A", "ProjectItem"),
        ("0x0050", "Library"),
        ("0x4018", "CaseStructure"),
        ("0x0041", "SubPanel"),
        ("0x0042", None),  # unknown, never expanded by guess
        ("0x4000", None),
    ],
)
def test_class_of_number(flags: str, name: str | None) -> None:
    assert class_of(flags) == name


@pytest.mark.parametrize(
    ("flags", "name"),
    [
        ("0x4001", "Terminal"),
        ("0x4008", "StringConstant"),
        ("0x400B", "ControlTerminal"),
        ("0x4010", "Function"),
        ("0x4017", "Sequence"),
        ("0x4027", "TopLevelDiagram"),
        ("0x402A", "Tunnel"),
        ("0x4032", "ForLoop"),
        ("0x4033", "WhileLoop"),
        ("0x4048", "OuterTerminal"),
        ("0x4053", "TimedLoop"),
        ("0x4070", "TimedSequence"),
    ],
)
def test_a_scripting_class_is_the_name_nis_hierarchy_spells(
    flags: str, name: str
) -> None:
    assert class_of(flags) == name


@pytest.mark.parametrize(
    "flags",
    ["0x4000", "0x4002", "0x4014", "0x401A", "0x404A", "0x404B", "0x405F", "0x406F"],
)
def test_a_scripting_number_with_no_exact_class_name_stays_unknown(
    flags: str,
) -> None:
    assert class_of(flags) is None
    assert class_number(flags) == int(flags, 16)


@pytest.mark.parametrize(
    ("flags", "number"), [("0x0042", 66), ("0x4000", 16384), ("0x0002", 2)]
)
def test_class_number_is_the_stored_number(flags: str, number: int) -> None:
    assert class_number(flags) == number
    assert class_number(None) is None


def test_no_ctl_flags_is_no_class() -> None:
    assert class_of(None) is None
    assert class_of("") is None


@pytest.mark.parametrize(
    ("flags", "name"),
    [
        ("0x0001", "Application"),
        ("0x0002", "VI"),
        ("0x0008", "Boolean"),
        ("0x0049", "Project"),
        ("0x0041", "SubPanel"),
        ("0x0042", None),
    ],
)
def test_reference_type_holds_the_class_name(
    tmp_path: Path, flags: str, name: str | None
) -> None:
    lv_type = _types(
        tmp_path, f'<TypeDesc Type="Refnum" RefType="LVObjCtl" CtlFlags="{flags}" />'
    )[0]
    assert lv_type.ref_type == "LVObjCtl"
    assert lv_type.server_class == name
    assert lv_type.class_id == (None if name else int(flags, 16))


def test_strict_reference_keeps_its_class_and_type(tmp_path: Path) -> None:
    result = _types(
        tmp_path,
        """\
        <TypeDesc Type="NumInt32" />
        <TypeDesc Type="Refnum" RefType="LVObjCtl" CtlFlags="0x002E">
            <TypeDesc TypeID="0" />
        </TypeDesc>""",
    )
    lv_type = result[1]
    assert lv_type.server_class == "MCListbox"
    assert lv_type.element_type is not None
    assert lv_type.element_type.underlying_type == "NumInt32"
    assert lv_type.type_descriptor() == "Control refnum{I32}"


def test_application_and_vi_words_are_unchanged(tmp_path: Path) -> None:
    result = _types(
        tmp_path,
        """\
        <TypeDesc Type="Refnum" RefType="LVObjCtl" CtlFlags="0x0001" />
        <TypeDesc Type="Refnum" RefType="LVObjCtl" CtlFlags="0x0002" />""",
    )
    assert result[0].type_descriptor() == "Application refnum"
    assert result[1].type_descriptor() == "VI refnum"


def test_other_class_is_a_control_reference_in_text(tmp_path: Path) -> None:
    result = _types(
        tmp_path,
        """\
        <TypeDesc Type="Refnum" RefType="LVObjCtl" CtlFlags="0x0049" />
        <TypeDesc Type="Refnum" RefType="LVObjCtl" CtlFlags="0x0042" />""",
    )
    assert [t.type_descriptor() for t in result.values()] == [
        "Control refnum",
        "Control refnum",
    ]


def test_neighbours_have_no_server_class(tmp_path: Path) -> None:
    result = _types(
        tmp_path,
        """\
        <TypeDesc Type="NumInt32" />
        <TypeDesc Type="Refnum" RefType="Queue">
            <TypeDesc TypeID="0" />
        </TypeDesc>
        <TypeDesc Type="Refnum" RefType="LVObjCtl" />""",
    )
    assert result[1].server_class is None
    assert result[1].type_descriptor() == "Queue refnum{I32}"
    assert result[2].server_class is None
