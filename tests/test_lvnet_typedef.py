"""lvnet text for a ``.ctl`` (spec 2.1):
``control-file '<identity>' with (status=<word>):`` with ``uses``,
``type : <definition> [; default <value>]`` and ``types``, read back
by ``read_control_file``. Each case is one tiny control: its exact lines, and the
control rebuilt from them."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from lvkit.graph.dependency_path import DependencyPath
from lvkit.graph.describe_typedef import describe_ctl_file
from lvkit.graph.lvnet_quoted import LvnetParseError
from lvkit.graph.lvnet_typedef import render_lvnet_typedef
from lvkit.graph.lvnet_typedef_parse import read_control_file
from lvkit.graph.models import TypedefStatus
from lvkit.graph.netlist_compare import compare_models, unexplained
from lvkit.graph.node_kinds import NodeType
from lvkit.graph.typedef import TypedefInfo, TypedefRef, display_default, typedef_fields
from lvkit.mcp import server as srv
from lvkit.models import ClusterField, EnumValue, LVType, LVTypeKind
from lvkit.refnum_tag import RefnumTag
from lvkit.session_class import SessionClass

from .conftest import SAMPLES_ROOT

_ICON_API = SAMPLES_ROOT / "ni-labview-icon-editor/vi.lib/LabVIEW Icon API"
_CLUSTER_CTL = _ICON_API / "API_Test Settings.ctl"

_STRING = LVType(LVTypeKind.PRIMITIVE, underlying_type="String")
_DBL = LVType(LVTypeKind.PRIMITIVE, underlying_type="NumFloat64")
_I32 = LVType(LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
_KEY = "/p/dir/Cfg.ctl"


def _info(**kw) -> TypedefInfo:
    base = {
        "key": _KEY,
        "name": "Cfg.ctl",
        "root_type": _DBL,
        "default": None,
        "fields": (),
        "uses": (),
        "owned_by": (),
        "used_by": (),
        "status": TypedefStatus.TYPEDEF,
        "saved_default": 0.0,
    }
    info = TypedefInfo(**{**base, **kw})
    if "default" in kw:
        return info
    shown = display_default(info.root_type, info.saved_default, True)
    fields = info.fields or typedef_fields(info.root_type.fields, info.saved_default)
    return replace(info, default=shown, fields=fields)


def _lines(info: TypedefInfo, *, verbose: bool = False) -> list[str]:
    return render_lvnet_typedef(info, verbose=verbose).splitlines()


def _round_trip(
    info: TypedefInfo, modes: tuple[bool, ...] = (False, True)
) -> TypedefInfo:
    """Each mode reads back to a control that writes the same text."""
    for verbose in modes:
        text = render_lvnet_typedef(info, verbose=verbose)
        back = read_control_file(text, info.key)
        assert unexplained(compare_models(info, back)) == []
        assert back.saved_default == info.saved_default
        assert render_lvnet_typedef(back, verbose=verbose) == text
    return back


def test_a_scalar_control_writes_its_type_and_a_default_that_differs() -> None:
    info = _info(saved_default=3.5, status=TypedefStatus.NOT_A_TYPEDEF)
    assert _lines(info) == [
        "control-file 'Cfg.ctl' with (status=control):",
        "  type : DBL ; default 3.5",
    ]
    _round_trip(info)


def test_a_default_equal_to_the_types_own_is_not_written() -> None:
    info = _info()
    assert _lines(info) == [
        "control-file 'Cfg.ctl' with (status=type-def):",
        "  type : DBL",
    ]
    _round_trip(info)


def test_a_default_the_file_does_not_record_is_unknown() -> None:
    info = _info(saved_default=None)
    assert _lines(info)[1] == "  type : DBL ; default ?"
    assert _round_trip(info).saved_default is None


def test_an_enum_control_writes_the_item_of_its_default() -> None:
    enum = LVType(
        LVTypeKind.ENUM,
        underlying_type="UnitUInt16",
        values={"Read": EnumValue(0), "Write": EnumValue(1)},
    )
    info = _info(root_type=enum, saved_default=1)
    text = _lines(info)[1]
    assert text.startswith("  type : Enum{U16, 'Read', 'Write'}")
    assert "default" in text and "Write" in text
    _round_trip(info)
    _round_trip(_info(root_type=enum, saved_default=0))


def test_a_strict_type_definition_has_its_own_status_word() -> None:
    info = _info(status=TypedefStatus.STRICT_TYPEDEF)
    assert _lines(info)[0] == "control-file 'Cfg.ctl' with (status=strict-type-def):"
    _round_trip(info)


def test_a_status_the_file_does_not_record_is_unknown() -> None:
    info = _info(status=None)
    assert _lines(info)[0] == "control-file 'Cfg.ctl' with (status=?):"
    assert _round_trip(info).status is None


def test_a_name_with_a_quote_is_escaped() -> None:
    info = _info(name="It's.ctl")
    assert _lines(info)[0] == "control-file 'It\\'s.ctl' with (status=type-def):"
    assert _round_trip(info).name == "It's.ctl"


def test_a_ring_control_writes_its_items_and_the_default_reads_back_as_an_item() -> (
    None
):
    ring = LVType(
        LVTypeKind.RING,
        underlying_type="NumUInt16",
        values={"DC": EnumValue(0), "AC": EnumValue(1)},
    )
    info = _info(root_type=ring, saved_default=1)
    assert _lines(info)[1].startswith("  type : Ring{U16, 'DC'=0, 'AC'=1}")
    back = _round_trip(info)
    assert back.default == "AC"


def test_the_cluster_a_new_array_element_holds_is_written_when_it_differs() -> None:
    element = LVType(
        LVTypeKind.CLUSTER, underlying_type="Cluster", fields=[ClusterField("N", _I32)]
    )
    template = {"N": "3"}
    array = LVType(
        LVTypeKind.ARRAY,
        underlying_type="Array",
        element_type=element,
        dimensions=1,
        dimension_sizes=(None,),
        element_default=template,
    )
    root = LVType(
        LVTypeKind.CLUSTER,
        underlying_type="Cluster",
        fields=[ClusterField("Rows", array)],
    )
    info = _info(root_type=root, saved_default={"Rows": []})
    assert (
        "Array{Cluster{'N' : I32}, element-default=Cluster('N'=3)}" in _lines(info)[1]
    )
    back = _round_trip(info)
    assert back.root_type.fields[0].type.element_default == template
    assert [(f.name, f.default) for f in back.fields[0].fields] == [("N", "3")]


def test_an_array_of_clusters_with_the_default_template_writes_none() -> None:
    element = LVType(
        LVTypeKind.CLUSTER, underlying_type="Cluster", fields=[ClusterField("N", _I32)]
    )
    array = LVType(
        LVTypeKind.ARRAY,
        underlying_type="Array",
        element_type=element,
        dimensions=1,
        dimension_sizes=(None,),
    )
    root = LVType(
        LVTypeKind.CLUSTER,
        underlying_type="Cluster",
        fields=[ClusterField("Rows", array)],
    )
    info = _info(root_type=root, saved_default={"Rows": []})
    assert "element-default" not in _lines(info)[1]
    _round_trip(info)


def test_a_ring_item_shown_disabled_is_named_in_the_braces() -> None:
    ring = LVType(
        LVTypeKind.RING,
        underlying_type="NumUInt16",
        values={"DC": EnumValue(0), "AC": EnumValue(1, disabled=True)},
    )
    info = _info(root_type=ring, saved_default=0)
    assert (
        _lines(info)[1] == "  type : Ring{U16, 'DC'=0, 'AC'=1, disabled-items=['AC']}"
    )
    back = _round_trip(info)
    assert (
        back.root_type.values["AC"].disabled
        and not back.root_type.values["DC"].disabled
    )


def _io_name(code: int) -> LVType:
    return LVType(LVTypeKind.PRIMITIVE, underlying_type="Tag", tag_code=code)


def test_a_reference_controls_own_record_extends_the_reference_braces() -> None:
    visa = LVType(
        LVTypeKind.PRIMITIVE,
        underlying_type="Refnum",
        ref_type="VisaRef",
        ref_ident="Instr",
        element_type=_io_name(4),
        refnum_tag=RefnumTag(
            tag_code=4,
            variant_index=2,
            dll_name="a'b",
            dll_path="C:/x.dll",
            session_class=SessionClass(
                type_class="Instr", display_filter=3, other=(("k", 'say "hi"'),)
            ),
        ),
    )
    differs = LVType(
        LVTypeKind.PRIMITIVE,
        underlying_type="Refnum",
        ref_type="IVIRef",
        ref_ident="niDCPower",
        element_type=_io_name(3),
        refnum_tag=RefnumTag(
            tag_code=3,
            variant_index=4,
            session_class=SessionClass(type_class="niScope"),
        ),
    )
    unlisted = LVType(
        LVTypeKind.PRIMITIVE,
        underlying_type="Refnum",
        ref_type="UsrDefndTag",
        element_type=_io_name(99),
        refnum_tag=RefnumTag(tag_code=99, variant_index=7),
    )
    root = LVType(
        LVTypeKind.CLUSTER,
        underlying_type="Cluster",
        fields=[
            ClusterField("Res", visa),
            ClusterField("Differs", differs),
            ClusterField("Other", unlisted),
        ],
    )
    info = _info(root_type=root, saved_default=None)
    text = _lines(info)[1]
    assert (
        "'Res' : VISAResourceNameRefnum{'Instr', IOName{visa-resource-name}, "
        "variant-index=2, dll-name='a\\'b', dll-path=\"C:/x.dll\", "
        "session-class=Session(type-class='Instr', display-filter=3, "
        "other=['k'=\"say \\\"hi\\\"\"])}"
    ) in text
    assert (
        "'Differs' : IVIRefnum{'niDCPower', IOName{ivi-logical-name}, "
        "variant-index=4, session-class=Session(type-class='niScope')}"
    ) in text
    assert (
        "'Other' : UserDefinedTagRefnum{IOName{?(tag-kind=99)}, variant-index=7}"
    ) in text
    back = _round_trip(info)
    assert back.root_type.fields[0].type == visa
    assert back.root_type.fields[1].type == differs
    assert back.root_type.fields[2].type == unlisted


def _uses() -> tuple[TypedefRef, ...]:
    return (
        TypedefRef(
            NodeType.TYPEDEF,
            "Dep.ctl",
            "/p/dir/sub/Dep.ctl",
            stored=DependencyPath("./sub/Dep.ctl", False),
        ),
        TypedefRef(  # a strict one, found somewhere else than its stored path
            NodeType.TYPEDEF,
            "Lib.lvlib:Strict.ctl",
            "/p/dir/Strict.ctl",
            stored=DependencyPath("../Strict.ctl", False, "./other/Strict.ctl"),
            strict=True,
        ),
        TypedefRef(NodeType.CLASS, "Cls.lvclass", None),  # records no path
        TypedefRef(
            NodeType.TYPEDEF,
            "Gone.ctl",
            None,
            stored=DependencyPath("<vilib>/Gone.ctl", True),
        ),
    )


def test_uses_entries_are_the_stored_paths_with_marks() -> None:
    info = _info(uses=_uses())
    assert _lines(info)[2:7] == [
        "  uses:",
        "    type-def 'Dep.ctl' with (path=\"./sub/Dep.ctl\")",
        "    type-def 'Lib.lvlib:Strict.ctl' with (path=\"../Strict.ctl\", "
        "status=strict-type-def)",
        "    class 'Cls.lvclass'",
        "    type-def 'Gone.ctl' with (path=\"<vilib>/Gone.ctl\", missing=True)",
    ]
    assert _lines(info, verbose=True)[2:7] == [
        "  uses:",
        "    type-def 'Dep.ctl' with (path=\"./sub/Dep.ctl\")",
        "    type-def 'Lib.lvlib:Strict.ctl' with (path=\"../Strict.ctl\", "
        'found="./other/Strict.ctl", status=strict-type-def)',
        "    class 'Cls.lvclass'",
        "    type-def 'Gone.ctl' with (path=\"<vilib>/Gone.ctl\", missing=True)",
    ]
    back = _round_trip(info, modes=(True,))  # found is verbose only
    assert back.uses[1].stored == DependencyPath(
        "../Strict.ctl", False, "./other/Strict.ctl"
    )
    assert back.uses[1].strict


def test_a_control_cannot_use_a_library() -> None:
    lib = TypedefRef(NodeType.LIBRARY, "L.lvlib", "/p/L.lvlib")
    with pytest.raises(ValueError, match="Cfg.ctl: a library is not a dependency kind"):
        render_lvnet_typedef(_info(uses=(lib,)))


def test_the_named_types_a_control_reaches_are_listed_in_both_modes() -> None:
    named = LVType(
        LVTypeKind.CLUSTER,
        underlying_type="Cluster",
        typedef_name="Inner.ctl",
        typedef_path="./Inner.ctl",
        fields=[ClusterField("A", _DBL)],
    )
    root = LVType(
        LVTypeKind.ARRAY,
        underlying_type="Array",
        element_type=named,
        dimensions=1,
        dimension_sizes=(None,),
    )
    info = _info(root_type=root, saved_default=None)
    for verbose in (False, True):
        assert _lines(info, verbose=verbose)[1:] == [
            "  type : Array{TypeDef{'Inner.ctl'}} ; default ?",
            "  types:",
            "    type 'Inner.ctl' : Cluster{'A' : DBL}",
        ]
    _round_trip(info)


def test_the_control_itself_is_not_in_its_own_types() -> None:
    own = LVType(
        LVTypeKind.CLUSTER, typedef_name="Cfg.ctl", fields=[ClusterField("A", _DBL)]
    )
    assert "types:" not in render_lvnet_typedef(_info(root_type=own))


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "no 'control-file' header"),
        ("typedef Cfg.ctl:", "line 1: expected"),
        ("control-file 'C':", "line 1: expected"),
        ("control-file 'C' with (status=plain):\n  type : DBL", "not a control status"),
        ("control-file 'C' with (status=control):", "expected a 'type :' line"),
        ("control-file 'C' with (status=control):\n  type : DBL ; note", "after the type"),  # noqa: E501
        (
            "control-file 'C' with (status=control):\n  type : DBL\n  front-panel:",
            "unexpected line after the document",
        ),
    ],
)
def test_a_document_that_is_not_a_control_file_is_refused(
    text: str, message: str
) -> None:
    with pytest.raises(LvnetParseError, match=message):
        read_control_file(text, _KEY)


def test_read_tools_reject_an_unknown_format() -> None:
    for tool, arg in ((srv.read_ctl, "x.ctl"), (srv.read_vi, "x.vi")):
        with pytest.raises(ValueError, match="Unknown format"):
            asyncio.run(tool(arg, format="text"))


@pytest.mark.needs_samples
@pytest.mark.skipif(not _CLUSTER_CTL.exists(), reason="icon-editor sample absent")
def test_a_real_cluster_control_through_describe_and_mcp() -> None:
    text = describe_ctl_file(_CLUSTER_CTL, fmt="lvnet")
    assert isinstance(text, str)
    assert text.startswith("control-file 'API_Test Settings.ctl' with (status=")
    assert "  type : Cluster{" in text and " ; default Cluster(" in text
    result = asyncio.run(srv.read_ctl(str(_CLUSTER_CTL), format="lvnet"))
    assert result == {"lvnet": text, "status": "Complete", "problems": []}
    verbose = describe_ctl_file(_CLUSTER_CTL, fmt="lvnet", verbose=True)
    assert isinstance(verbose, str) and "  types:" in verbose
    assert "    type 'LabVIEW Icon API.lvlib:API_Text Colors.ctl' : Cluster{" in verbose
    back = read_control_file(verbose, str(_CLUSTER_CTL))
    assert render_lvnet_typedef(back, verbose=True) == verbose
