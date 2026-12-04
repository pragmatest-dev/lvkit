"""The net reference a wire's source builds, one tiny diagram per kind: the model
holds the reference (the class and its fields), the views compute its text
(``netref_text``), and the verbose lvnet text reads back to the same kind."""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from pathlib import Path

import pytest

from lvkit.graph.border_kind import BorderKind
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import (
    NetlistFeedback,
    NetlistInstance,
    build_netlist_from_graph,
)
from lvkit.graph.netlist_models import (
    ConstantRef,
    ControlRef,
    FeedbackRef,
    NetlistModule,
    NetRef,
    NodeTerminal,
    StructureTerminal,
    UnresolvedRef,
)
from lvkit.graph.netref_text import (
    feedback_ref_text,
    net_names,
    ref_bare,
    ref_node,
    ref_occurrence,
    ref_render,
    structure_terminal_text,
)
from lvkit.graph.render_lvnet import render_lvnet
from tests import structure_xml_cases as cases
from tests.error_diagrams import I32 as _ERROR_I32
from tests.error_diagrams import (
    Project,
    Vi,
    project,  # noqa: F401
)
from tests.error_diagrams import increment as _increment_vi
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
from tests.test_in_place_map import MAP_TYPES
from tests.test_in_place_map import _structure as _in_place_structure
from tests.test_in_place_whole_value import _structure as _whole_value_structure
from tests.test_lvnet_for_loop_shift_register import _loop_xml
from tests.test_sequence_locals import _load as _load_sequence_local


def _modules(views: Views) -> tuple[NetlistModule, NetlistModule]:
    """The module built from the graph and the one read back from its verbose text.
    The terse text names the same structure terminals: terse writes no
    ``(id <uid>)`` on a structure's header, so its uid is read from its nets."""
    built = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    terse = reconstruct_module(parse_lvnet(views.terse))
    assert _structure_terminals(terse) == _structure_terminals(rebuilt)
    return built, rebuilt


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
    assert ref_bare(ref, names) == "x+1"
    assert (
        ref_render(ref, names, qualified=True)
        == "Increment#1.x+1"
    )
    assert "      in 'x' : I32 = 'Increment'#10::'x+1'" in views.lvnet
    back = _input_net(rebuilt, "20")
    assert isinstance(back, NodeTerminal)
    assert (back.node_uid, back.name, back.index) == ("10", "x+1", 0)


def test_an_input_binding_holds_its_terminals_index(tmp_path: Path) -> None:
    """The builder fills the binding's index from the terminal (terminal 23 of
    Increment_20 is its input, index 1; its output is 0); the reader recovers the
    same index from the order of the lines."""
    xml = root_diagram(
        [increment(10), increment(20)],
        [srn(800, [constant(701, I32, 7)])],
        [wire(901, 701, 13), wire(902, 11, 23)],
    )
    views = load(tmp_path, xml)
    built, rebuilt = _modules(views)
    assert _instance(built, "20").inputs[0].index == 1
    assert _instance(rebuilt, "20").inputs[0].index == 1


def test_a_constant_is_a_constant_reference(tmp_path: Path) -> None:
    xml = root_diagram(
        [increment(10)], [srn(800, [constant(701, I32, 7)])], [wire(901, 701, 13)]
    )
    views = load(tmp_path, xml)
    built, rebuilt = _modules(views)
    ref = _input_net(built, "10")
    assert isinstance(ref, ConstantRef)
    assert (ref.constant_uid, ref.value, ref.lv_type.underlying_type) == (  # type: ignore[union-attr]
        "701",
        "7",
        "NumInt32",
    )
    names = net_names(built)
    assert ref_node(ref, names.names_by_uid) is None
    assert ref_bare(ref, names) == "7"
    assert "      in 'x' : I32 (constant=#701) = 7" in views.lvnet
    back = _input_net(rebuilt, "10")
    assert isinstance(back, ConstantRef)
    assert (back.constant_uid, back.value) == ("701", "7")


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
    assert ref_bare(ref, names) == "gain"
    assert "      in 'x' : I32 = front-panel::'gain'" in views.lvnet
    back = _input_net(rebuilt, "10")
    assert isinstance(back, ControlRef)
    assert (back.name, back.terminal_uid) == ("gain", None)


def test_a_structure_terminal_is_a_structure_net(tmp_path: Path) -> None:
    views = load(tmp_path, cases.case_xml())
    built, rebuilt = _modules(views)
    scope = built.body[0]
    assert scope.uid == "600"  # type: ignore[union-attr]
    ref = _input_net(built, "810")
    assert ref == StructureTerminal("600", BorderKind.CASE_OUTPUT, 0)
    names = net_names(built)
    assert ref_node(ref, names.names_by_uid) is None
    assert ref_bare(ref, names) == "case_600.out0"
    assert structure_terminal_text(ref, names, "::") == "case_600::out0"
    assert "      in 'x' : I32 = case_600::out0" in views.lvnet
    back = _input_net(rebuilt, "810")
    assert back == ref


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
    assert ref_bare(ref, names) == "999.999"
    assert "      in 'x' : I32 = 999::999" in views.lvnet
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
    assert ref_bare(ref, names) == (
        f"{names.names_by_uid['10']}.0"
    )
    assert _input_net(rebuilt, "20") == ref


def _structure_terminals(value: object) -> list[StructureTerminal]:
    """Every structure border a model value holds, in order of appearance."""
    if isinstance(value, StructureTerminal):
        return [value]
    if isinstance(value, list | tuple):
        return [t for item in value for t in _structure_terminals(item)]
    if is_dataclass(value) and not isinstance(value, type):
        return [
            t
            for f in fields(value)
            for t in _structure_terminals(getattr(value, f.name))
        ]
    return []


def _kinds(module: NetlistModule) -> set[BorderKind]:
    return {t.kind for t in _structure_terminals(module)}


@pytest.mark.parametrize(
    ("xml", "expected"),
    [
        pytest.param(cases.case_xml(), {BorderKind.CASE_OUTPUT}, id="case_output"),
        pytest.param(
            cases.loop_xml("whileLoop"),
            {BorderKind.STRUCTURE_INPUT},
            id="while_input_tunnel",
        ),
        pytest.param(
            cases.flat_sequence_xml(),
            {BorderKind.STRUCTURE_INPUT, BorderKind.FRAME_OUTPUT},
            id="flat_sequence_tunnels",
        ),
        pytest.param(
            cases.loop_iteration_xml(),
            {BorderKind.ITERATION, BorderKind.LOOP_OUTPUT},
            id="for_loop_iteration_and_output",
        ),
        pytest.param(
            root_diagram(
                [_whole_value_structure(with_body=True)],
                [
                    srn(800, [fp_terminal(5030, 30), fp_terminal(5031, 31)]),
                    '<SL__arrayElement uid="100" />',
                ],
                [wire(901, 5030, 101), wire(902, 103, 5031)],
            ),
            {BorderKind.IN_PLACE_OUTPUT},
            id="in_place_output",
        ),
        pytest.param(
            _loop_xml(listed=True),
            {BorderKind.SHIFT_REGISTER},
            id="for_loop_shift_register",
        ),
        pytest.param(
            cases.event_xml(),
            {
                BorderKind.EVENT_TIMEOUT,
                BorderKind.EVENT_DYNAMIC,
                BorderKind.FRAME_OUTPUT,
            },
            id="event_borders",
        ),
    ],
)
def test_each_border_kind_reads_back_as_itself(
    tmp_path: Path, xml: str, expected: set[BorderKind]
) -> None:
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml({30: "x"}, {31: "y"}, pane={0: 30, 1: 31}),
        encoding="utf-8",
    )
    views = load(tmp_path, xml)
    built, rebuilt = _modules(views)
    kinds = _kinds(built)
    assert expected <= kinds, kinds
    assert _structure_terminals(rebuilt) == _structure_terminals(built)


def test_a_feedback_node_output_is_a_feedback_reference(
    project: Project,  # noqa: F811
) -> None:
    """``count`` is a Feedback Node's value plus one: Increment reads the node's
    output, which is ``fb0`` in the text. The reader names the node by the handle
    ``fb0`` (the node's own uid is not written)."""
    vi = Vi("Fb.vi")
    count = vi.indicator("count", _ERROR_I32)
    fb = vi.feedback_node(_ERROR_I32, initializer=False)
    inc = _increment_vi(vi)
    vi.wire(fb["read"], inc["in"])
    vi.wire(inc["out"], fb["write"], count)
    project.add(vi)
    views = project.views("Fb.vi")
    built = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    (feedback,) = (i for i in built.body if isinstance(i, NetlistFeedback))
    reads = [i for i in built.body if isinstance(i, NetlistInstance)]
    (ref,) = {
        b.net for i in reads for b in i.inputs if isinstance(b.net, FeedbackRef)
    }
    assert ref == FeedbackRef(feedback_uid=feedback.uid)
    assert feedback.net == "fb0"
    assert feedback_ref_text(ref, net_names(built)) == "fb0"
    assert "= fb0\n" in views.lvnet
    (rebuilt_feedback,) = (i for i in rebuilt.body if isinstance(i, NetlistFeedback))
    back = {
        b.net
        for i in rebuilt.body
        if isinstance(i, NetlistInstance)
        for b in i.inputs
        if isinstance(b.net, FeedbackRef)
    }
    assert back == {FeedbackRef(feedback_uid=rebuilt_feedback.uid)}
    assert feedback_ref_text(next(iter(back)), net_names(rebuilt)) == "fb0"


def test_a_sequence_local_reads_back_as_itself(tmp_path: Path) -> None:
    graph, vi_name = _load_sequence_local(tmp_path)
    built = build_netlist_from_graph(graph, vi_name)
    rebuilt = reconstruct_module(parse_lvnet(render_lvnet(built, verbose=True)))
    assert BorderKind.SEQUENCE_LOCAL in _kinds(built)
    assert [(t.kind, t.ordinal) for t in _structure_terminals(rebuilt)] == [
        (t.kind, t.ordinal) for t in _structure_terminals(built)
    ]


def test_the_borders_of_an_in_place_element_structure_read_back_as_themselves(
    tmp_path: Path,
) -> None:
    """A map's tiles are the structure's border nodes: the key and default the
    structure's input ports feed are read inside (``get<k>``) and the value written
    back goes to a border input (``put<k>``)."""
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml(
            {30: "m", 31: "k", 32: "d"},
            {33: "mo", 34: "ko", 35: "nf"},
            pane={0: 30, 1: 31, 2: 32, 3: 33, 4: 34, 5: 35},
        ),
        encoding="utf-8",
    )
    xml = root_diagram(
        [_in_place_structure()],
        [
            srn(
                800,
                [
                    fp_terminal(5030, 30),
                    fp_terminal(5031, 31),
                    fp_terminal(5032, 32),
                    fp_terminal(5033, 33),
                    fp_terminal(5034, 34),
                    fp_terminal(5035, 35),
                    constant(700, I32, 1),
                ],
            ),
            '<SL__arrayElement uid="100" />',
        ],
        [
            wire(901, 5030, 101),
            wire(902, 5031, 102),
            wire(903, 5032, 103),
            wire(904, 104, 5033),
            wire(905, 105, 5034),
            wire(906, 106, 5035),
            wire(907, 700, 135),
        ],
    )
    views = load(tmp_path, xml, MAP_TYPES)
    built, rebuilt = _modules(views)
    assert {BorderKind.IN_PLACE_GET, BorderKind.IN_PLACE_PUT} <= _kinds(built)
    assert _structure_terminals(rebuilt) == _structure_terminals(built)
