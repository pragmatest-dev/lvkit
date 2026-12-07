"""The strict losslessness check (spec §18 item 1): the model rebuilt from the
verbose lvnet text equals the model built from the graph, field by field, except
for the fields ``FIELD_RULES`` names. Unit cases of the comparison itself, then
every tiny diagram of the structure and placement cases."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path

from lvkit.graph.interface_order import WiringRequirement
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_compare import (
    FIELD_RULES,
    FieldKind,
    FieldMismatch,
    compare_models,
    unexplained,
)
from lvkit.graph.netlist_models import (
    ConnectorPaneTerminal,
    NetlistInstance,
    NetlistModule,
    NetlistOutput,
    NodeTerminal,
)
from lvkit.models import LVType, LVTypeKind
from tests import placement_cases as placement
from tests import structure_xml_cases as structures
from tests.lvnet_lossless import assert_lossless
from tests.structure_diagrams import load

# ---------------------------------------------------------------------------
# The table
# ---------------------------------------------------------------------------


def test_every_rule_names_a_dataclass_field() -> None:
    for (owner, name), rule in FIELD_RULES.items():
        assert name in {f.name for f in dataclasses.fields(owner)}, (owner, name)
        if rule.kind is FieldKind.KNOWN_LOSS:
            assert rule.phase, (owner, name)
        else:
            assert rule.phase is None and not rule.tiny, (owner, name)


def test_no_field_is_a_known_loss() -> None:
    """The round trip exempts nothing that lvnet should carry: every field of the
    model is carried, derived or not carried by the spec's own list (§11.3)."""
    assert [
        key for key, rule in FIELD_RULES.items() if rule.kind is FieldKind.KNOWN_LOSS
    ] == []


# ---------------------------------------------------------------------------
# The comparison, on hand-built models
# ---------------------------------------------------------------------------


def _output(lv_type: LVType | None = None) -> NetlistOutput:
    return NetlistOutput(
        net=NodeTerminal(node_uid="5", name="x+1"), type="I32", lv_type=lv_type
    )


def _module(
    *outputs: NetlistOutput, uid: str = "5", vi_name: str = "T.vi"
) -> NetlistModule:
    instance = NetlistInstance(
        uid=uid, name="Increment", occurrence=None, inputs=[], outputs=list(outputs)
    )
    return NetlistModule(vi_name=vi_name, inputs=[], outputs=[], body=[instance])


def _only(found: list[FieldMismatch]) -> FieldMismatch:
    assert len(found) == 1, found
    return found[0]


def test_compare_models_equal_models_have_no_mismatch() -> None:
    assert compare_models(_module(_output()), _module(_output())) == []


def test_compare_models_a_changed_uid_is_one_unexplained_mismatch() -> None:
    found = compare_models(_module(_output(), uid="5"), _module(_output(), uid="6"))
    mismatch = _only(found)
    assert (mismatch.owner, mismatch.field, mismatch.detail) == (
        NetlistInstance,
        "uid",
        "value",
    )
    assert mismatch.path == "module.body[0].uid"
    assert mismatch.rule is None
    assert unexplained(found) == found


def test_compare_models_a_type_against_none_is_a_type_mismatch() -> None:
    i32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="I32")
    mismatch = _only(compare_models(_module(_output(i32)), _module(_output())))
    assert (mismatch.owner, mismatch.field, mismatch.detail) == (
        NetlistOutput,
        "lv_type",
        "type",
    )
    assert mismatch.rule is None  # a lost type is never explained by a rule


def test_compare_models_a_different_list_length_is_a_length_mismatch() -> None:
    mismatch = _only(compare_models(_module(_output()), _module(_output(), _output())))
    assert (mismatch.owner, mismatch.field, mismatch.detail) == (
        NetlistInstance,
        "outputs",
        "length",
    )


def test_compare_models_a_difference_inside_a_type_is_the_types_field() -> None:
    i32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="I32")
    u8 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="U8")
    mismatch = _only(compare_models(_module(_output(i32)), _module(_output(u8))))
    assert (mismatch.owner, mismatch.field) == (LVType, "underlying_type")


def _pane_module(default: float) -> NetlistModule:
    module = _module()
    module.connector_pane.terminals.append(
        ConnectorPaneTerminal(
            name="x",
            type="DBL",
            direction="input",
            index=0,
            wiring_requirement=WiringRequirement.REQUIRED,
            default=default,
        )
    )
    return module


def test_compare_models_nan_equals_nan() -> None:
    nan = float("nan")
    assert compare_models(_pane_module(nan), _pane_module(nan)) == []


def test_compare_models_nan_against_a_number_differs() -> None:
    mismatch = _only(compare_models(_pane_module(float("nan")), _pane_module(1.0)))
    assert (mismatch.owner, mismatch.field) == (ConnectorPaneTerminal, "default")


def test_compare_models_a_field_the_text_does_not_carry_is_not_compared() -> None:
    assert compare_models(_module(), _module(vi_name="Other.vi")) == []


# ---------------------------------------------------------------------------
# Every tiny diagram
# ---------------------------------------------------------------------------

_STRUCTURE_DIAGRAMS: dict[str, Callable[[], str]] = {
    "case": structures.case_xml,
    "case unwired selector": lambda: structures.case_xml(wire_selector=False),
    "case read input": lambda: structures.case_xml(read_input=True),
    "for loop": lambda: structures.loop_xml("forLoop"),
    "while loop": lambda: structures.loop_xml("whileLoop"),
    "while loop continue if true": lambda: structures.loop_xml(
        "whileLoop", stop_if_true=False
    ),
    "flat sequence": structures.flat_sequence_xml,
    "stacked sequence": structures.stacked_sequence_xml,
    "disable": structures.disable_xml,
    "event": structures.event_xml,
    "conditional disable": structures.conditional_disable_xml,
    "type specialization": lambda: structures.conditional_disable_xml(
        type_specialization=True
    ),
    "event on control": structures.event_on_control_xml,
    "flat sequence hand over": structures.flat_sequence_hand_over_xml,
    "flat sequence hand over unread": lambda: structures.flat_sequence_hand_over_xml(
        read_in_frame=False
    ),
}

_PLACEMENT_KINDS = [
    "case",
    "whileLoop",
    "forLoop",
    "event",
    "flat",
    "stacked",
    "disable",
    "inplace",
]

_PLACEMENT_DIAGRAMS: dict[str, Callable[[], str]] = {
    **{
        f"placement {kind}": (lambda k=kind: placement.placement_xml(k))
        for kind in _PLACEMENT_KINDS
    },
    "placement nested": placement.nested_xml,
    "placement case without terminals": placement.case_in_without_terminals,
}


def _models(tmp_path: Path, xml: str) -> tuple[NetlistModule, NetlistModule]:
    """The model built from the diagram and the one rebuilt from its verbose text."""
    (tmp_path / "T_FPHb.xml").write_text(placement.FRONT_PANEL, encoding="utf-8")
    views = load(tmp_path, xml)
    module = build_netlist_from_graph(views.graph, views.vi)
    text = render_lvnet(module, display_name="T.vi", verbose=True)
    return module, reconstruct_module(parse_lvnet(text))


def test_tiny_diagrams_round_trip_losslessly(tmp_path: Path) -> None:
    diagrams = {**_STRUCTURE_DIAGRAMS, **_PLACEMENT_DIAGRAMS}
    seen: set[tuple[type, str]] = set()
    for i, (label, build) in enumerate(diagrams.items()):
        directory = tmp_path / f"d{i}"
        directory.mkdir()
        module, rebuilt = _models(directory, build())
        assert_lossless(module, rebuilt, label)
        seen |= {(m.owner, m.field) for m in compare_models(module, rebuilt)}
    shown = {key for key, rule in FIELD_RULES.items() if rule.tiny}
    assert seen == shown, (
        "the tiny diagrams show a known loss with no tiny=True row, or a tiny=True "
        f"row they no longer show: extra {sorted(map(str, seen - shown))}, "
        f"missing {sorted(map(str, shown - seen))}"
    )
