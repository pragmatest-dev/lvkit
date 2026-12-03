"""A class constant's default value names its class (``LibName``) and keeps its
``LibVersion`` text."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from lvkit.parser.class_default import ClassDefault, class_default
from lvkit.parser.data_fill import DefaultDataSpace


def _space(fill_inner: str) -> DefaultDataSpace:
    fill = ET.fromstring(f"<DataFill>{fill_inner}</DataFill>")
    return DefaultDataSpace(index_shift=0, fills={7: fill})


def _instance(name: str | None, version: str | None = "0.0.0.0") -> str:
    inner = f"<LibName><![CDATA[{name}]]></LibName>" if name is not None else ""
    if version is not None:
        inner += f"<LibVersion>{version}</LibVersion>"
    return f"<UDClassInst>{inner}</UDClassInst>"


def test_a_two_level_library_name_is_joined_with_colons() -> None:
    name = "&#x10;CfgManager.lvlib&#x15;ConfigManager.lvclass&#x00;"
    assert class_default(_space(_instance(name)), "7") == ClassDefault(
        "CfgManager.lvlib:ConfigManager.lvclass", "0.0.0.0"
    )


def test_a_plain_class_has_one_component() -> None:
    name = "&#x11;Delimiter.lvclass&#x00;"
    assert class_default(_space(_instance(name, "1.2.3.4")), "7") == ClassDefault(
        "Delimiter.lvclass", "1.2.3.4"
    )


def test_labview_object_is_read_as_the_text_stored() -> None:
    assert class_default(_space(_instance("LabVIEW Object")), "7") == ClassDefault(
        "LabVIEW Object", "0.0.0.0"
    )


def test_no_name_is_none_and_the_version_is_kept() -> None:
    assert class_default(_space(_instance(None)), "7") == ClassDefault(None, "0.0.0.0")
    assert class_default(_space(_instance(None, None)), "7") == ClassDefault(None, None)


def test_a_value_that_is_not_a_class_instance_is_none() -> None:
    assert class_default(_space("<String>x</String>"), "7") is None
    assert class_default(None, "7") is None
    assert class_default(_space(_instance("x")), None) is None


def test_a_class_constant_keeps_its_class_through_the_parser() -> None:
    from lvkit.parser.nodes.constant import extract_constants

    root = ET.fromstring(
        "<root><nodeList>"
        '<SL__arrayElement class="term" uid="50">'
        '<dco class="bDConstDCO" uid="51"><typeDesc>TypeID(1)</typeDesc>'
        "<tdOffset>7</tdOffset></dco></SL__arrayElement></nodeList></root>"
    )
    name = "&#x10;CfgManager.lvlib&#x15;ConfigManager.lvclass&#x00;"
    (const,) = extract_constants(root, _space(_instance(name, "3.0.0.1")))
    assert const.value_class == "CfgManager.lvlib:ConfigManager.lvclass"
    assert const.value_class_version == "3.0.0.1"
    (plain,) = extract_constants(root)
    assert plain.value_class is None
    assert plain.value_class_version is None
