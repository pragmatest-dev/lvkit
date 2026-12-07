"""A VI that holds two versions of one typedef (spec §10.2, "One typedef, one copy
per VI file"): the entry is the VI's own copy, a copy that differs is written where
it stands, a ring or a reference record is not on a wire, and a reference's
session annotation is read with the VI. Every case round trips with no exemption."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph import load_vi_by_path
from lvkit.graph.construction import wire_view
from lvkit.graph.lvnet_named_types import collect_named_types
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_compare import compare_models, types_equal, unexplained
from lvkit.graph.netlist_models import (
    ConnectorPane,
    ConnectorPaneTerminal,
    ConstantRef,
    DependencyKind,
    NetlistDependency,
    NetlistInstance,
    NetlistInstanceKind,
    NetlistModule,
    NetlistOutput,
    NetlistTerminalBinding,
    NodeTerminal,
    WiringRequirement,
)
from lvkit.load_mode import LoadMode
from lvkit.models import (
    ClusterField,
    EnumValue,
    LVType,
    LVTypeKind,
)
from lvkit.refnum_tag import RefnumTag
from lvkit.session_class import SessionClass
from tests.lvnet_lossless import assert_lossless
from tests.samples import SAMPLES_ROOT

_LINE = "Lib:Line.ctl"


def _scalar(underlying: str, **fields: object) -> LVType:
    return LVType(
        LVTypeKind.PRIMITIVE,
        underlying_type=underlying,
        **fields,  # type: ignore[arg-type]
    )


def _cluster(identity: str | None, **members: LVType) -> LVType:
    return LVType(
        LVTypeKind.CLUSTER,
        underlying_type="Cluster",
        typedef_name=identity,
        fields=[ClusterField(name, t) for name, t in members.items()],
    )


def _line(*extra: str) -> LVType:
    """``Lib:Line.ctl`` with a ``name`` field and one more per ``extra``."""
    members = {"name": _scalar("String")} | {n: _scalar("NumInt32") for n in extra}
    return _cluster(_LINE, **members)


def _terminal(
    name: str, direction: str, index: int, lv_type: LVType
) -> ConnectorPaneTerminal:
    return ConnectorPaneTerminal(
        name=name,
        type="x",
        direction=direction,
        index=index,
        wiring_requirement=WiringRequirement.UNKNOWN,
        default=None,
        lv_type=lv_type,
    )


def _callee(*terminals: ConnectorPaneTerminal) -> NetlistDependency:
    return NetlistDependency(
        DependencyKind.SUBVI, "Callee.vi", "./Callee.vi", list(terminals)
    )


def _module(
    body: list[NetlistInstance] | None = None,
    pane: list[ConnectorPaneTerminal] | None = None,
    dependencies: list[NetlistDependency] | None = None,
) -> NetlistModule:
    return NetlistModule(
        vi_name="Synthetic.vi",
        inputs=[],
        outputs=[],
        body=list(body or []),
        connector_pane=ConnectorPane(pattern_id=None, terminals=pane or []),
        dependencies=dependencies or [],
    )


def _instance(lv_type: LVType, uid: str = "7") -> NetlistInstance:
    """A node whose output wire carries ``lv_type``."""
    return NetlistInstance(
        uid=uid,
        name="Parse",
        occurrence=None,
        inputs=[],
        outputs=[
            NetlistOutput(net=NodeTerminal(uid, "out", 0), type="x", lv_type=lv_type)
        ],
        kind=NetlistInstanceKind.SUBVI,
    )


def _round_trip(module: NetlistModule) -> tuple[str, NetlistModule]:
    text = render_lvnet(module, display_name="Synthetic.vi", verbose=True)
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert unexplained(compare_models(module, rebuilt)) == []
    assert render_lvnet(rebuilt, display_name="Synthetic.vi", verbose=True) == text
    return text, rebuilt


def test_the_entry_is_the_vis_own_copy_not_a_dependencys() -> None:
    own, callee = _line(), _line("extra")
    module = _module(
        body=[_instance(own)],
        dependencies=[_callee(_terminal("line", "input", 0, callee))],
    )
    assert collect_named_types(module, verbose=True)[_LINE] is own
    text, rebuilt = _round_trip(module)
    assert f"    type '{_LINE}' : Cluster{{'name' : String}}\n" in text + "\n"
    assert (
        f"      in 'line'@0 : TypeDef{{'{_LINE}' : "
        "Cluster{'name' : String, 'extra' : I32}}"
    ) in text
    assert rebuilt.dependencies[0].interface[0].lv_type == callee


def test_a_dependency_alone_holding_the_identity_gives_the_entry() -> None:
    callee = _line("extra")
    module = _module(dependencies=[_callee(_terminal("line", "input", 0, callee))])
    text, _ = _round_trip(module)
    assert "'extra' : I32}" in text
    assert f"in 'line'@0 : TypeDef{{'{_LINE}'}}" in text


def test_a_copy_written_twice_is_one_generated_type() -> None:
    module = _module(
        body=[_instance(_line())],
        dependencies=[
            _callee(
                _terminal("a", "input", 0, _line("extra")),
                _terminal("b", "output", 1, _line("extra")),
            )
        ],
    )
    text, _ = _round_trip(module)
    assert f"in 'a'@0 : TypeDef{{'{_LINE}' : 'Cluster 1'}}" in text
    assert f"out 'b'@1 : TypeDef{{'{_LINE}' : 'Cluster 1'}}" in text
    assert "    type 'Cluster 1' : Cluster{'name' : String, 'extra' : I32}" in text


def _nested(outer_extra: str | None, inner: LVType) -> LVType:
    members = {"inner": inner}
    if outer_extra:
        members[outer_extra] = _scalar("NumInt32")
    return _cluster("Lib:Outer.ctl", **members)


def _inner(*items: str) -> LVType:
    return LVType(
        LVTypeKind.ENUM,
        underlying_type="UnitUInt16",
        typedef_name="Lib:Inner.ctl",
        values={n: EnumValue(i) for i, n in enumerate(items)},
    )


def test_only_a_nested_typedef_whose_own_copy_differs_is_written_in_full() -> None:
    own = _nested(None, _inner("a", "b"))
    same_inner = _nested("extra", _inner("a", "b"))
    new_inner = _nested(None, _inner("a", "b", "c"))
    module = _module(
        body=[_instance(own)],
        dependencies=[
            _callee(
                _terminal("x", "input", 0, same_inner),
                _terminal("y", "input", 1, new_inner),
            )
        ],
    )
    text, _ = _round_trip(module)
    assert (
        "in 'x'@0 : TypeDef{'Lib:Outer.ctl' : Cluster{'inner' : "
        "TypeDef{'Lib:Inner.ctl'}, 'extra' : I32}}"
    ) in text
    assert (
        "in 'y'@1 : TypeDef{'Lib:Outer.ctl' : Cluster{'inner' : "
        "TypeDef{'Lib:Inner.ctl' : Enum{U16, 'a', 'b', 'c'}}}}"
    ) in text


def test_a_node_terminal_holding_another_copy_is_written_where_it_stands() -> None:
    callee = _line("extra")
    module = _module(body=[_instance(_line(), "5"), _instance(callee, "6")])
    text, rebuilt = _round_trip(module)
    assert text.count(f"TypeDef{{'{_LINE}' :") == 1
    assert f"TypeDef{{'{_LINE}' : Cluster{{'name' : String, 'extra' : I32}}}}" in text
    assert rebuilt.body[1].outputs[0].lv_type == callee  # type: ignore[union-attr]


_TASK_SESSION = SessionClass(display_filter=4104)


def _ring(identity: str | None) -> LVType:
    return LVType(
        LVTypeKind.RING,
        underlying_type="NumUInt32",
        typedef_name=identity,
        values={"VISA Defaults": EnumValue(0), "Exclusive Lock": EnumValue(1)},
    )


def test_a_ring_typedef_is_its_number_on_a_wire() -> None:
    ring = _ring("Lib:Mode.ctl")
    on_wire = wire_view(ring)
    assert on_wire.kind == LVTypeKind.PRIMITIVE and on_wire.values is None
    assert on_wire.typedef_name == "Lib:Mode.ctl"
    node = _instance(on_wire)
    module = _module(body=[node], pane=[_terminal("mode", "input", 0, ring)])
    text = render_lvnet(module, display_name="Synthetic.vi", verbose=True)
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert render_lvnet(rebuilt, display_name="Synthetic.vi", verbose=True) == text
    assert "in 'mode'@0 : TypeDef{'Lib:Mode.ctl'}" in text
    assert "out 'out'" in text and text.count("TypeDef{'Lib:Mode.ctl'}") == 2
    assert "TypeDef{'Lib:Mode.ctl' :" not in text
    assert rebuilt.connector_pane.terminals[0].lv_type == ring
    assert rebuilt.body[0].outputs[0].lv_type == on_wire  # type: ignore[union-attr]


def test_a_ring_and_a_reference_record_inside_a_wire_type_are_dropped() -> None:
    task = LVType(
        LVTypeKind.PRIMITIVE,
        underlying_type="Refnum",
        ref_type="UsrDefndTag",
        ref_ident="Task",
        element_type=LVType(LVTypeKind.PRIMITIVE, underlying_type="Tag", tag_code=9),
        refnum_tag=RefnumTag(tag_code=9, session_class=_TASK_SESSION),
    )
    wrapped = LVType(
        LVTypeKind.ARRAY,
        underlying_type="Array",
        element_type=_cluster(None, task=task, ring=_ring(None)),
    )
    shown = wire_view(wrapped)
    assert shown.element_type is not None and shown.element_type.fields is not None
    task_field, ring_field = (f.type for f in shown.element_type.fields)
    assert task_field is not None and task_field.refnum_tag is None
    assert ring_field is not None and ring_field.kind == LVTypeKind.PRIMITIVE
    assert wire_view(shown) is shown


def test_the_types_that_stay_as_they_are_come_back_unchanged() -> None:
    plain = _cluster(None, a=_scalar("NumInt32"))
    assert wire_view(plain) is plain


def test_two_types_are_equal_field_by_field() -> None:
    assert types_equal(_line("a"), _line("a"))
    assert not types_equal(_line("a"), _line("b"))
    assert not types_equal(_ring("Lib:Mode.ctl"), wire_view(_ring("Lib:Mode.ctl")))


@pytest.mark.parametrize("code", [3, 4, 9])
def test_a_tag_that_stores_only_its_types_kind_is_no_record(code: int) -> None:
    io_name = LVType(LVTypeKind.PRIMITIVE, underlying_type="Tag", tag_code=code)
    assert not RefnumTag(tag_code=code).has_record(code)
    assert RefnumTag(tag_code=code).has_record(None)
    assert RefnumTag(tag_code=code, session_class=_TASK_SESSION).has_record(code)
    assert RefnumTag(tag_code=code, dll_name="x").has_record(code)
    assert (
        LVType(
            LVTypeKind.PRIMITIVE, underlying_type="Refnum", element_type=io_name
        ).io_name_code
        == code
    )


_USERLIB = SAMPLES_ROOT / "OpenG/extracted/File Group 0/user.lib"
_SESSIONS = SAMPLES_ROOT / "measurement-plugin-labview/Source/Runtime"
_WRITE_LINES = (
    SAMPLES_ROOT / "DCAF-DAQModule/source/module/configuration/Write Lines.vi"
)
_CREATE_CLIENT = (
    _SESSIONS / "Clients/Session Management V1/Session Reservation/Create Client.vi"
)
_VISA_CREATE = _SESSIONS / "Sessions/VISA/Session Factory/Create.vi"
_GENERATE_ICON = (
    SAMPLES_ROOT
    / "ni-labview-icon-editor/vi.lib/LabVIEW Icon API/Examples"
    / "Advanced Generate LV Icon.vi"
)
_INIT = SAMPLES_ROOT / "DCAF-DAQModule/source/module/execution/init.vi"
_LINE_ID = "DAQmx Module Configuration.lvclass:Line.ctl"


def _verbose_text(path: Path) -> tuple[NetlistModule, str]:
    graph, vi = load_vi_by_path(
        path, LoadMode.MINIMAL, userlib_root=_USERLIB, layout=False
    )
    module = build_netlist_from_graph(graph, vi)
    return module, render_lvnet(module, display_name=path.name, verbose=True)


@pytest.mark.needs_samples
@pytest.mark.parametrize(
    "path", [_WRITE_LINES, _CREATE_CLIENT, _VISA_CREATE, _GENERATE_ICON, _INIT]
)
def test_the_vi_round_trips_with_no_exemption(path: Path) -> None:
    module, text = _verbose_text(path)
    assert_lossless(module, reconstruct_module(parse_lvnet(text)), path.name)


@pytest.mark.needs_samples
def test_write_lines_writes_its_callees_copy_of_line_ctl_where_it_stands() -> None:
    _, text = _verbose_text(_WRITE_LINES)
    entry = (
        f"    type '{_LINE_ID}' : Cluster{{'channel' : Class{{'TBM channel.lvclass'}}, "
        "'Physical Channel' : String, 'Measurement Type' : TypeDef{'DAQmx Module "
        "Configuration.lvclass:Measurement Type.ctl'}, 'Parameters' : "
        "TypeDef{'DAQmx Module Configuration.lvclass:Parameters.ctl'}}"
    )
    assert entry in text.splitlines()
    assert (
        f"      in 'Line in'@11 : TypeDef{{'{_LINE_ID}' : 'Cluster 1'}} required ;"
    ) in text
    assert f"      out 'Line out'@3 : TypeDef{{'{_LINE_ID}' : 'Cluster 1'}} ;" in text
    assert "    type 'Cluster 1' : Cluster{'Channel Array' : Array{" in text


@pytest.mark.needs_samples
def test_create_client_keeps_its_own_copy_as_the_entry() -> None:
    _, text = _verbose_text(_CREATE_CLIENT)
    lines = text.splitlines()
    request = "ni.measurementlink.discovery.v1.api.lvlib:"
    request += "ni_measurementlink_discovery_v1_ResolveServiceRequest.ctl"
    assert (
        f"    type '{request}' : Cluster{{'provided_interface' : String, "
        "'service_class' : String, 'deployment_target' : String, "
        "'version' : String}"
    ) in lines
    assert (
        f"      in 'request data'@11 : TypeDef{{'{request}' : "
        "Cluster{'provided_interface' : String, 'service_class' : String}} required"
    ) in text
    assert sum(f"TypeDef{{'{request}' :" in line for line in lines) == 1


@pytest.mark.needs_samples
def test_a_ring_typedef_reads_as_its_number_on_a_wire_in_visa_create() -> None:
    module, text = _verbose_text(_VISA_CREATE)
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert_lossless(module, rebuilt, _VISA_CREATE.name)
    ring = "NI Session Management VISA.lvlib:VISA Open Access Mode.ctl"
    assert f"TypeDef{{'{ring}' :" not in text


@pytest.mark.needs_samples
def test_a_session_annotation_is_one_text_whatever_each_callee_indexes_it_by() -> None:
    _, text = _verbose_text(_INIT)
    assert "variant-index" not in text
    entries = [
        line
        for line in text.splitlines()
        if line.startswith("    type '") and "DAQ Tasks.ctl" in line
    ]
    assert len(entries) == 1
    assert text.count("DAQ Tasks.ctl' :") == 1


def test_an_error_cluster_labelled_in_capitals_is_a_plain_cluster() -> None:
    capitals = _cluster(
        None,
        Status=_scalar("Boolean"),
        Code=_scalar("NumInt32"),
        Source=_scalar("String"),
    )
    standard = _cluster(
        None,
        status=_scalar("Boolean"),
        code=_scalar("NumInt32"),
        source=_scalar("String"),
    )
    module = _module(body=[_instance(capitals, "5"), _instance(standard, "6")])
    text, rebuilt = _round_trip(module)
    assert (
        "out 'out'@0 : Cluster{'Status' : Boolean, 'Code' : I32, 'Source' : String}"
    ) in text
    assert "out 'out'@0 : Error" in text
    assert rebuilt.body[0].outputs[0].lv_type == capitals  # type: ignore[union-attr]


def _constant_input(site: LVType, constant: LVType) -> NetlistInstance:
    return NetlistInstance(
        uid="9",
        name="Use Mode",
        occurrence=None,
        inputs=[
            NetlistTerminalBinding(
                name="mode",
                type="x",
                net=ConstantRef(
                    constant_uid="77", value="0", lv_type=constant, label="m"
                ),
                default=None,
                lv_type=site,
                index=0,
            )
        ],
        outputs=[],
        kind=NetlistInstanceKind.SUBVI,
    )


def test_a_constant_holds_its_typedefs_control_view_with_no_type_setting() -> None:
    ring = _ring("Lib:Mode.ctl")
    module = _module(
        body=[_constant_input(wire_view(ring), ring)],
        dependencies=[_callee(_terminal("mode", "input", 0, ring))],
    )
    text, rebuilt = _round_trip(module)
    assert (
        "in 'mode'@0 : TypeDef{'Lib:Mode.ctl'} with (constant=#77, "
        'constant-label="m") = 0' in text
    )
    assert "constant-type" not in text
    assert rebuilt.body[0].inputs[0].net.lv_type == ring  # type: ignore[union-attr]
    assert rebuilt.body[0].inputs[0].lv_type == wire_view(ring)  # type: ignore[union-attr]


def test_a_constant_whose_copy_is_not_the_entrys_writes_its_structure() -> None:
    ring = _ring("Lib:Mode.ctl")
    other = _ring("Lib:Mode.ctl")
    other.values = {"Only": EnumValue(0)}
    module = _module(
        body=[_constant_input(wire_view(ring), other)],
        dependencies=[_callee(_terminal("mode", "input", 0, ring))],
    )
    text, rebuilt = _round_trip(module)
    assert "constant-type=TypeDef{'Lib:Mode.ctl' : Ring{U32, 'Only'=0}}" in text
    assert rebuilt.body[0].inputs[0].net.lv_type == other  # type: ignore[union-attr]


def test_one_structure_is_one_name_at_a_wire_and_in_an_entry() -> None:
    ring = _ring("Lib:Mode.ctl")
    spec = _cluster(None, mode=wire_view(ring), x=_scalar("NumInt32"))
    outer = _cluster("Lib:Outer.ctl", spec=spec)
    module = _module(
        body=[_instance(outer, "5"), _instance(spec, "6")],
        dependencies=[_callee(_terminal("mode", "input", 0, ring))],
    )
    text, _ = _round_trip(module)
    assert (
        "    type 'Cluster 1' : "
        "Cluster{'mode' : TypeDef{'Lib:Mode.ctl' : U32}, 'x' : I32}"
    ) in text
    assert "    type 'Lib:Outer.ctl' : Cluster{'spec' : 'Cluster 1'}" in text
    assert text.count("'Cluster 1'") == 3
