"""A structure's JSON holds only the keys its kind uses, in lvnet's words, and reads
back to the model it was written from."""

from __future__ import annotations

from typing import Any

import pytest

from lvkit.graph.border_kind import BorderKind
from lvkit.graph.netlist_compare import compare_models, unexplained
from lvkit.graph.netlist_events import NetlistEvent, ThisVIEventSource
from lvkit.graph.netlist_json import (
    netlist_from_json,
    netlist_to_dict,
    netlist_to_json,
)
from lvkit.graph.netlist_models import (
    CaseMatch,
    DefaultValue,
    ErrorCase,
    EtaMerge,
    NetlistFrame,
    NetlistInstance,
    NetlistModule,
    NetlistScope,
    NodeTerminal,
    ScopeKind,
    ScopeTerminal,
    ScopeTerminalSide,
    StructureTerminal,
)
from lvkit.models import DisableStructureKind, LVType, LVTypeKind, TunnelMode

_I32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")


def _module(scope: NetlistScope) -> NetlistModule:
    return NetlistModule(vi_name="m.vi", inputs=[], outputs=[], body=[scope])


def _scope(kind: ScopeKind, frames: list[NetlistFrame], **fields: Any) -> NetlistScope:
    return NetlistScope(uid="5", kind=kind, frames=frames, **fields)


_CASES: list[tuple[str, NetlistScope, list[set[str]]]] = [
    (
        "case-structure",
        _scope(
            ScopeKind.CASE,
            [
                NetlistFrame(body=[], matches=(CaseMatch(1),)),
                NetlistFrame(
                    body=[],
                    is_default=True,
                    error_case=ErrorCase.NO_ERROR,
                    all_codes=True,
                ),
            ],
        ),
        [
            {"body", "is_default", "matches"},
            {"body", "is_default", "matches", "error_case", "all_codes"},
        ],
    ),
    (
        "for-loop",
        _scope(ScopeKind.FOR, [NetlistFrame(body=[])]),
        [{"body"}],
    ),
    (
        "while-loop",
        _scope(ScopeKind.WHILE, [NetlistFrame(body=[])]),
        [{"body"}],
    ),
    (
        "flat-sequence",
        _scope(ScopeKind.SEQUENCE, [NetlistFrame(body=[], index=0)]),
        [{"body", "index"}],
    ),
    (
        "stacked-sequence",
        _scope(
            ScopeKind.SEQUENCE,
            [NetlistFrame(body=[], index=0)],
            sequence_is_flat=False,
        ),
        [{"body", "index"}],
    ),
    (
        "diagram-disable",
        _scope(ScopeKind.DISABLED, [NetlistFrame(body=[], active=True)]),
        [{"body", "is_default", "condition", "active"}],
    ),
    (
        "conditional-disable",
        _scope(
            ScopeKind.DISABLED,
            [NetlistFrame(body=[], condition="DEBUG == 1", is_default=False)],
            disable_kind=DisableStructureKind.CONDITIONAL,
        ),
        [{"body", "is_default", "condition", "active"}],
    ),
    (
        "type-specialization",
        _scope(
            ScopeKind.DISABLED,
            [NetlistFrame(body=[])],
            disable_kind=DisableStructureKind.TYPE_SPEC,
        ),
        [{"body", "is_default", "condition", "active"}],
    ),
    (
        "event-structure",
        _scope(
            ScopeKind.EVENT,
            [
                NetlistFrame(
                    body=[],
                    index=0,
                    events=[NetlistEvent(ThisVIEventSource(), 1)],
                    displayed_label="[0] This VI",
                )
            ],
        ),
        [{"body", "index", "events", "displayed_label"}],
    ),
    (
        "in-place-element",
        _scope(ScopeKind.INPLACE, [NetlistFrame(body=[])]),
        [{"body"}],
    ),
]


@pytest.mark.parametrize(("word", "scope", "frame_keys"), _CASES)
def test_a_structure_writes_its_word_and_only_its_kinds_frame_keys(
    word: str, scope: NetlistScope, frame_keys: list[set[str]]
) -> None:
    written = netlist_to_dict(_module(scope))["body"][0]
    assert written["kind"] == word
    assert "sequence_is_flat" not in written
    assert "disable_kind" not in written
    assert [set(frame) for frame in written["frames"]] == frame_keys


@pytest.mark.parametrize(("word", "scope", "frame_keys"), _CASES)
def test_a_structure_reads_back_to_the_model_it_was_written_from(
    word: str, scope: NetlistScope, frame_keys: list[set[str]]
) -> None:
    module = _module(scope)
    for verbose in (False, True):
        back = netlist_from_json(netlist_to_json(module, verbose=verbose))
        assert not unexplained(compare_models(module, back))
        (rebuilt,) = back.body
        assert isinstance(rebuilt, NetlistScope)
        assert rebuilt.kind is scope.kind
        assert rebuilt.sequence_is_flat is scope.sequence_is_flat
        assert rebuilt.disable_kind is scope.disable_kind


def test_a_loop_tunnel_with_indexing_disabled_has_no_mode_and_reads_back() -> None:
    """Indexing is a word; Last Value on an output and a plain tunnel on an input
    are no mode, and read back as the mode the tunnel's direction and its loop
    give."""
    loop = _scope(
        ScopeKind.FOR,
        [NetlistFrame(body=[])],
        terminals=[
            ScopeTerminal(
                net=StructureTerminal("5", BorderKind.STRUCTURE_INPUT, 0),
                direction=ScopeTerminalSide.IN,
                mode=TunnelMode.PASSTHROUGH,
            ),
            ScopeTerminal(
                net=StructureTerminal("5", BorderKind.LOOP_OUTPUT, 0),
                direction=ScopeTerminalSide.OUT,
                mode=TunnelMode.LAST_VALUE,
            ),
            ScopeTerminal(
                net=StructureTerminal("5", BorderKind.LOOP_OUTPUT, 1),
                direction=ScopeTerminalSide.OUT,
                mode=TunnelMode.CONCATENATING,
            ),
        ],
        outputs=[
            EtaMerge(
                net=StructureTerminal("5", BorderKind.LOOP_OUTPUT, 0),
                value=DefaultValue(value=0, lv_type=_I32),
            )
        ],
    )
    module = _module(loop)
    terminals = netlist_to_dict(module)["body"][0]["terminals"]
    assert ["mode" in t for t in terminals] == [False, False, True]
    assert terminals[2]["mode"] == "concatenating"
    assert [t["net"]["direction"] for t in terminals] == ["in", "out", "out"]
    back = netlist_from_json(netlist_to_json(module))
    (rebuilt,) = back.body
    assert isinstance(rebuilt, NetlistScope)
    assert [t.mode for t in rebuilt.terminals] == [
        TunnelMode.PASSTHROUGH,
        TunnelMode.LAST_VALUE,
        TunnelMode.CONCATENATING,
    ]


def test_a_reference_names_the_node_and_the_structure_it_points_at() -> None:
    loop = _scope(
        ScopeKind.WHILE,
        [NetlistFrame(body=[])],
        condition=NodeTerminal(node_uid="9", name="out", index=0),
    )
    node = NetlistInstance(
        uid="9", name="Not", occurrence=None, inputs=[], outputs=[]
    )
    module = NetlistModule(vi_name="m.vi", inputs=[], outputs=[], body=[loop, node])
    written = netlist_to_dict(module)["body"][0]["condition"]
    assert written == {"node": "9", "name": "Not", "terminal": "out", "index": 0}
