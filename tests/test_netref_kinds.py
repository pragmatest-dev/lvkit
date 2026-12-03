"""The net reference a wire's source builds, one tiny diagram per kind: the model
holds the reference (the class and its fields), the views compute its text
(``netref_text``), and the verbose lvnet text reads back to the same kind."""

from __future__ import annotations

from pathlib import Path

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import NetlistInstance, build_netlist_from_graph
from lvkit.graph.netlist_models import (
    ConstantRef,
    ControlRef,
    NetlistModule,
    NetRef,
    NodeTerminal,
    StructureNet,
    UnresolvedRef,
)
from lvkit.graph.netref_text import (
    net_names,
    ref_bare,
    ref_node,
    ref_occurrence,
    ref_render,
)
from tests import structure_xml_cases as cases
from tests.structure_diagrams import (
    I32,
    Views,
    constant,
    fp_terminal,
    front_panel_xml,
    increment,
    load,
    one_input_primitive,
    root_diagram,
    srn,
    wire,
)


def _modules(views: Views) -> tuple[NetlistModule, NetlistModule]:
    """The module built from the graph and the one read back from its verbose text."""
    built = build_netlist_from_graph(views.graph, views.vi)
    return built, reconstruct_module(parse_lvnet(views.lvnet))


def _instance(module: NetlistModule, uid: str) -> NetlistInstance:
    (found,) = (
        i for i in module.body if isinstance(i, NetlistInstance) and i.uid == uid
    )
    return found


def _input_net(module: NetlistModule, uid: str) -> NetRef:
    net = _instance(module, uid).inputs[0].net
    assert net is not None
    return net


def test_a_node_output_is_a_node_terminal(tmp_path: Path) -> None:
    """Increment_20 reads the output of Increment_10, which a constant drives. Both
    are named Increment, so the references count them: ``#1`` and ``#2``."""
    xml = root_diagram(
        [increment(10), increment(20)],
        [srn(800, [constant(701, I32, 7)])],
        [wire(901, 701, 13), wire(902, 11, 23)],
    )
    views = load(tmp_path, xml)
    built, rebuilt = _modules(views)
    ref = _input_net(built, "20")
    assert ref == NodeTerminal(node_uid="10", name="x+1", index=0)
    names = net_names(built)
    assert ref_node(ref, names.names_by_uid) == "Increment"
    assert ref_occurrence(ref, names.occurrence_by_uid) == 1
    assert ref_bare(ref, names.names_by_uid, names.occurrence_by_uid) == "x+1"
    assert (
        ref_render(ref, names.names_by_uid, names.occurrence_by_uid, qualified=True)
        == "Increment#1.x+1"
    )
    assert "      in   x   : I32 = Increment_10::x+1\n" in views.lvnet
    back = _input_net(rebuilt, "20")
    assert isinstance(back, NodeTerminal)
    assert (back.node_uid, back.name, back.index) == ("10", "x+1", None)


def test_a_constant_is_a_constant_reference(tmp_path: Path) -> None:
    xml = root_diagram(
        [increment(10)], [srn(800, [constant(701, I32, 7)])], [wire(901, 701, 13)]
    )
    views = load(tmp_path, xml)
    built, rebuilt = _modules(views)
    ref = _input_net(built, "10")
    assert ref == ConstantRef(
        constant_uid="701", value_text="7", lvnet_value="7", default_type=None
    )
    names = net_names(built)
    assert ref_node(ref, names.names_by_uid) is None
    assert ref_bare(ref, names.names_by_uid, names.occurrence_by_uid) == "7"
    assert "      in   x   : I32 = 7\n" in views.lvnet
    back = _input_net(rebuilt, "10")
    assert isinstance(back, ConstantRef)
    assert (back.constant_uid, back.value_text, back.lvnet_value) == (None, "7", "7")


def test_a_front_panel_control_is_a_control_reference(tmp_path: Path) -> None:
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml({10: "gain"}, {}), encoding="utf-8"
    )
    xml = root_diagram(
        [increment(10)], [srn(800, [fp_terminal(5010, 10)])], [wire(901, 5010, 13)]
    )
    views = load(tmp_path, xml)
    built, rebuilt = _modules(views)
    ref = _input_net(built, "10")
    assert ref == ControlRef(name="gain", terminal_uid="5010")
    names = net_names(built)
    assert ref_node(ref, names.names_by_uid) is None
    assert ref_bare(ref, names.names_by_uid, names.occurrence_by_uid) == "gain"
    assert "      in   x   : I32 = gain\n" in views.lvnet
    back = _input_net(rebuilt, "10")
    assert isinstance(back, ControlRef)
    assert (back.name, back.terminal_uid) == ("gain", None)


def test_a_structure_terminal_is_a_structure_net(tmp_path: Path) -> None:
    views = load(tmp_path, cases.case_xml())
    built, rebuilt = _modules(views)
    scope = built.body[0]
    assert scope.uid == "600"  # type: ignore[union-attr]
    ref = _input_net(built, "810")
    assert ref == StructureNet(text="case_600.out0")
    names = net_names(built)
    assert ref_node(ref, names.names_by_uid) is None
    assert ref_bare(ref, names.names_by_uid, names.occurrence_by_uid) == (
        "case_600.out0"
    )
    assert "      in   x   : I32 = case_600::out0\n" in views.lvnet
    back = _input_net(rebuilt, "810")
    assert back == StructureNet(text="case_600::out0")


def test_a_source_the_diagram_does_not_have_is_an_unresolved_reference(
    tmp_path: Path,
) -> None:
    xml = root_diagram([increment(10)], [], [wire(901, 999, 13)])
    views = load(tmp_path, xml)
    built, rebuilt = _modules(views)
    ref = _input_net(built, "10")
    assert ref == UnresolvedRef(node_name="999", terminal="999")
    names = net_names(built)
    assert ref_node(ref, names.names_by_uid) == "999"
    assert ref_bare(ref, names.names_by_uid, names.occurrence_by_uid) == "999.999"
    assert "      in   x   : I32 = 999::999\n" in views.lvnet
    assert _input_net(rebuilt, "10") == ref


def test_an_unnamed_terminal_is_its_index_on_both_sides(tmp_path: Path) -> None:
    """A node with no catalog entry names no terminal: the reference holds the
    index, the text writes it, and the reader reads the same index back."""
    xml = root_diagram(
        [one_input_primitive(10, 99999), increment(20)],
        [srn(800, [constant(701, I32, 7)])],
        [wire(901, 701, 13), wire(902, 11, 23)],
    )
    views = load(tmp_path, xml)
    built, rebuilt = _modules(views)
    ref = _input_net(built, "20")
    assert ref == NodeTerminal(node_uid="10", name=None, index=0)
    names = net_names(built)
    assert ref_bare(ref, names.names_by_uid, names.occurrence_by_uid) == (
        f"{names.names_by_uid['10']}.0"
    )
    assert _input_net(rebuilt, "20") == ref
