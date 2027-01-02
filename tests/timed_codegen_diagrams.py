"""Tiny Timed Loops and Timed Sequences with their four data nodes, built on the
``Vi`` harness of ``tests/error_diagrams.py`` and written as the heap XML the
parser reads: the structure names its data nodes by tag, each data node is an
``xDataNode`` whose xTunnel terminals carry the ``<id>`` of the ``Timing`` field
they show, and the Timing chain is wired.

The Input Node's stored state is a typed value no tiny file carries, so ``state``
gives the decoded state a test wants and ``stored_state`` makes the graph read it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from lvkit.graph.models import PrimitiveNode
from lvkit.graph.timed_structure import DataNodeState
from lvkit.models import ClusterField, LVType, LVTypeKind, TimingField, unique_names
from tests.error_diagrams import (
    BOOL,
    ERR,
    I32,
    STR,
    Project,
    Scope,
    Structure,
    Vi,
    _ref,
)

F = TimingField

_HIDDEN = 0x800000
# A term's flags for the structure's hidden timing input and output.
_TIMING_IN_FLAGS, _TIMING_OUT_FLAGS = 8687680, 8392768

# (field, type id, is output, hidden)
Spec = tuple[int, int, bool, bool]
TIMING = 0


def shown(field_: TimingField, type_id: int, *, output: bool = False) -> Spec:
    return (int(field_), type_id, output, False)


def _terminals(vi: Vi, specs: list[Spec]) -> tuple[str, dict[int, int]]:
    xml = ""
    uids: dict[int, int] = {}
    for field_id, type_id, output, hidden in specs:
        uid = vi.next_uid(2)
        term_flags = _HIDDEN if hidden else 0
        dco_flags = 513 if output else 128
        xml += (
            f'<SL__arrayElement class="term" uid="{uid}">'
            f"<objFlags>{term_flags}</objFlags>"
            f'<dco class="xTunnel" uid="{uid + 1}"><objFlags>{dco_flags}</objFlags>'
            f"<typeDesc>TypeID({type_id})</typeDesc>"
            f"<id>{str(field_id).encode().hex().upper()}</id></dco>"
            "</SL__arrayElement>"
        )
        uids[field_id] = uid
    return xml, uids


def data_node(vi: Vi, scope: Scope, specs: list[Spec]) -> tuple[int, dict[int, int]]:
    """An ``xDataNode`` in ``scope`` with the terminals ``specs``: its uid and the
    terminal uids by field id (0 is the hidden Timing terminal)."""
    terms, uids = _terminals(vi, specs)
    uid = vi.next_uid()
    scope.nodes.append(
        f'<SL__arrayElement class="xDataNode" uid="{uid}">'
        f'<termList elements="{len(specs)}">{terms}</termList>'
        "<bounds>(20, 60, 58, 311)</bounds></SL__arrayElement>"
    )
    return uid, uids


@dataclass
class Timed:
    """A Timed Loop or Timed Sequence under construction: the terminals of its four
    data nodes by field id, and the structure's own."""

    structure: Structure
    body: Scope
    input: dict[int, int] = field(default_factory=dict)
    left: dict[int, int] = field(default_factory=dict)
    right: dict[int, int] = field(default_factory=dict)
    output: dict[int, int] = field(default_factory=dict)
    # The uid of each data node by role word (``role=``).
    nodes: dict[str, int] = field(default_factory=dict)

    @property
    def stop(self) -> int:
        return self.structure.faces[0]


def timed_loop(
    vi: Vi,
    *,
    input: list[Spec] = (),  # type: ignore[assignment]
    left: list[Spec] = (),  # type: ignore[assignment]
    right: list[Spec] = (),  # type: ignore[assignment]
    output: list[Spec] = (),  # type: ignore[assignment]
    tunnels: list[tuple[int, bool]] = (),  # type: ignore[assignment]
) -> Timed:
    """A Timed Loop whose data nodes show the given terminals (each with its hidden
    Timing terminal), the chain wired. Read the loop's border terminals from
    ``Timed.structure.tunnels``."""
    hidden_in: Spec = (TIMING, I32, True, True)
    hidden_out: Spec = (TIMING, I32, False, True)
    structure = vi.loop("whileLoop", tunnels=tunnels)
    body = structure.scopes[0]
    input_uid, input_terms = data_node(vi, vi.root, [hidden_in, *input])
    output_uid, output_terms = data_node(vi, vi.root, [hidden_out, *output])
    left_uid, left_terms = data_node(vi, body, [hidden_in, *left])
    right_uid, right_terms = data_node(vi, body, [hidden_in, *right])
    timing = vi.next_uid(6)
    timing_xml = (
        f'<SL__arrayElement class="term" uid="{timing}">'
        f"<objFlags>{_TIMING_IN_FLAGS}</objFlags>"
        f'<dco class="lTiming" uid="{timing + 1}"><objFlags>65544</objFlags>'
        f'<termList elements="2">{_ref(timing + 2)}{_ref(timing)}</termList>'
        "<dsw>2048</dsw></dco></SL__arrayElement>"
        f'<SL__arrayElement class="term" uid="{timing + 3}">'
        f"<objFlags>{_TIMING_OUT_FLAGS}</objFlags>"
        f'<dco class="lTiming" uid="{timing + 4}"><objFlags>9</objFlags>'
        f'<termList elements="2">{_ref(timing + 5)}{_ref(timing + 3)}</termList>'
        "</dco></SL__arrayElement>"
    )
    tags = (
        f'<configNode uid="{input_uid}" /><outputNode uid="{output_uid}" />'
        f'<timeDataNodeDMux uid="{left_uid}" /><timeDataNodeMux uid="{right_uid}" />'
    )
    build = structure.xml

    def xml() -> str:
        text = build().replace('class="whileLoop"', 'class="timeLoop"', 1)
        head, count = text.split('<termList elements="', 1)[1].split('">', 1)
        text = text.replace(
            f'<termList elements="{head}">',
            f'<termList elements="{int(head) + 2}">{timing_xml}',
            1,
        )
        return text.replace("<loopTestDCO", f"{tags}<loopTestDCO", 1)

    structure.xml = xml
    vi.wire(input_terms[TIMING], timing)
    vi.wire(timing + 3, output_terms[TIMING])
    return Timed(
        structure,
        body,
        input_terms,
        left_terms,
        right_terms,
        output_terms,
        {
            "input": input_uid,
            "left-data": left_uid,
            "right-data": right_uid,
            "output": output_uid,
        },
    )


def timed_sequence_node(
    vi: Vi,
    *,
    input: list[Spec] = (),  # type: ignore[assignment]
    left: list[Spec] = (),  # type: ignore[assignment]
    right: list[Spec] = (),  # type: ignore[assignment]
    output: list[Spec] = (),  # type: ignore[assignment]
    tunnels: list[int] = (),  # type: ignore[assignment]
) -> Timed:
    """A Timed Sequence with one frame whose data nodes show the given terminals.
    ``tunnels`` are the type ids of the frame's input tunnels."""
    hidden_in: Spec = (TIMING, I32, True, True)
    hidden_out: Spec = (TIMING, I32, False, True)
    structure = vi.flat_sequence([list(tunnels)])
    body = structure.scopes[0]
    input_uid, input_terms = data_node(vi, vi.root, [hidden_in, *input])
    output_uid, output_terms = data_node(vi, vi.root, [hidden_out, *output])
    left_uid, left_terms = data_node(vi, body, [hidden_in, *left])
    right_uid, right_terms = data_node(vi, body, [hidden_in, *right])
    build = structure.xml
    outer, diag = vi.next_uid(), vi.next_uid()

    def xml() -> str:
        text = build()
        text = text.replace('class="flatSequence"', 'class="timeFlatSequence"', 1)
        text = text.replace('class="sequenceFrame"', 'class="timeFlatSequenceFrame"')
        text = text.replace(
            "</diagramList></SL__arrayElement></sequenceList>",
            f'</diagramList><timeDataNodeDMux uid="{left_uid}" />'
            f'<timeDataNodeMux uid="{right_uid}" />'
            "</SL__arrayElement></sequenceList>",
            1,
        )
        return (
            f'<SL__arrayElement class="timeSequence" uid="{outer}">'
            '<termList elements="0" /><bounds>(20, 80, 300, 300)</bounds>'
            f'<diagramList elements="1"><SL__arrayElement class="diag" uid="{diag}">'
            f'<zPlaneList elements="1">{text}</zPlaneList>'
            '<nodeList elements="0" /><signalList elements="0" />'
            "</SL__arrayElement></diagramList>"
            f'<configNode uid="{input_uid}" /><outputNode uid="{output_uid}" />'
            "</SL__arrayElement>"
        )

    structure.xml = xml
    return Timed(
        structure,
        body,
        input_terms,
        left_terms,
        right_terms,
        output_terms,
        {
            "input": input_uid,
            "left-data": left_uid,
            "right-data": right_uid,
            "output": output_uid,
        },
    )


def tick_vi(name: str = "tick.vi") -> Vi:
    """A VI with one Boolean indicator, ``stop``, the loop's stop value."""
    vi = Vi(name)
    vi.indicator("stop", BOOL)
    return vi


TICK = """
    from types import SimpleNamespace

    CALLS = []

    def tick(stop_after={stop_after}):
        CALLS.append(1)
        return SimpleNamespace(stop=len(CALLS) >= stop_after)
"""


def stopping_loop(vi: Vi, timed: Timed) -> None:
    """Wire the loop's stop terminal to a ``tick`` subVI call inside it."""
    with vi.inside(timed.body):
        calls = vi.subvi("tick.vi", stop=(0, BOOL, True))
    vi.wire(calls["stop"], timed.stop)


def stored_state(
    monkeypatch: pytest.MonkeyPatch,
    listed: tuple[int, ...] = (),
    **timing: str | int | None,
) -> None:
    """Make every Input Node read as storing ``timing`` in its ``Timing`` cluster
    (``source_type`` ``"1"`` for a software clock; the other fields are the
    ``TimingField`` names in lower case); ``listed`` are the ``ID`` of the fields the
    state lists as shown."""
    names = [f.name for f in TimingField]
    keys = unique_names(names)
    held: dict[str, str] = {}
    for key, member in zip(keys, TimingField):
        value = timing.get(member.name.lower())
        if value is not None:
            held[key] = f"'{value}'" if isinstance(value, str) else str(value)
        else:
            held[key] = "''"
    string = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String")
    number = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
    text = {F.SOURCE_NAME, F.STRUCTURE_NAME, F.SOURCE_TYPE, F.SECONDARY_SOURCE_TYPE}
    cluster = LVType(
        kind=LVTypeKind.CLUSTER,
        underlying_type="Cluster",
        fields=[
            ClusterField(name=m.name, type=string if m in text else number)
            for m in TimingField
        ],
    )
    state_type = LVType(
        kind=LVTypeKind.CLUSTER,
        underlying_type="Cluster",
        fields=[
            ClusterField(name="Timing", type=cluster),
            ClusterField(name="Size", type=string),
            ClusterField(name="Hidden", type=string),
        ],
    )
    state = {
        "Timing": held,
        "Size": [{"ID": str(field_id)} for field_id in listed],
        "Hidden": [],
    }
    monkeypatch.setattr(
        "lvkit.graph.timed_structure.read_state",
        lambda _node: DataNodeState(state, state_type),
    )


_TEXT_FIELDS = {F.SOURCE_NAME, F.STRUCTURE_NAME, F.SOURCE_TYPE, F.SECONDARY_SOURCE_TYPE}


def timing_state(
    listed: tuple[int, ...] = (), target_data: str = "", **timing: str | int
) -> DataNodeState:
    """An Input Node's stored state whose ``Timing`` fields have LabVIEW's own labels:
    ``timing`` by the ``TimingField`` names in lower case, every other field its type's
    default (``0`` or an empty string); ``listed`` are the fields the node offers as
    terminals and ``target_data`` is the text of the ``Target Specific Data`` setting
    beside the cluster."""
    fields, held = [], {}
    for member in TimingField:
        is_text = member in _TEXT_FIELDS
        kind = "String" if is_text else "NumInt32"
        fields.append(
            ClusterField(
                name=member.label,
                type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=kind),
            )
        )
        value = timing.get(member.name.lower(), "" if is_text else 0)
        held[member.label] = f"'{value}'" if is_text else str(value)
    ids = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String")
    cluster = LVType(kind=LVTypeKind.CLUSTER, underlying_type="Cluster", fields=fields)
    return DataNodeState(
        {
            "Timing": held,
            "Size": [{"ID": str(int(field_id))} for field_id in listed],
            "Hidden": [],
            "Invisible": "''",
            "Input?": "''",
            "timing src wired?": "''",
            "Target Specific Data": f"'{target_data}'",
            "G Only Data": "''",
        },
        LVType(
            kind=LVTypeKind.CLUSTER,
            underlying_type="Cluster",
            fields=[
                ClusterField(name="Timing", type=cluster),
                ClusterField(name="Size", type=ids),
                ClusterField(name="Hidden", type=ids),
                ClusterField(name="Invisible", type=ids),
                ClusterField(name="Input?", type=ids),
                ClusterField(name="timing src wired?", type=ids),
                ClusterField(name="Target Specific Data", type=ids),
                ClusterField(name="G Only Data", type=ids),
            ],
        ),
    )


def states_by_vi(
    monkeypatch: pytest.MonkeyPatch, states: dict[str, DataNodeState]
) -> None:
    """Make the Input Nodes of each VI, by file name, read as storing its state, so two
    versions of a Timed Loop can store different settings."""

    def read(node: PrimitiveNode) -> DataNodeState:
        for name, state in states.items():
            if name in node.id:
                return state
        return DataNodeState()

    monkeypatch.setattr("lvkit.graph.timed_structure.read_state", read)


def unreadable_state(monkeypatch: pytest.MonkeyPatch, reason: str) -> None:
    """Make every Input Node's stored state fail to decode, for ``reason``."""
    monkeypatch.setattr(
        "lvkit.graph.timed_structure.read_state",
        lambda _node: DataNodeState(unreadable=reason),
    )


__all__ = [
    "BOOL",
    "ERR",
    "I32",
    "STR",
    "F",
    "Project",
    "Timed",
    "states_by_vi",
    "stopping_loop",
    "stored_state",
    "tick_vi",
    "timed_loop",
    "timing_state",
]


def stored_roles(monkeypatch: pytest.MonkeyPatch, timed: Timed, **types: str) -> None:
    """Make each data node named by a role word (``left_data`` for ``left-data``)
    store a state whose ``DataNode_Type`` is the given value; a node not named
    stores no state."""
    string = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String")
    names = ["Timing", "Size", "Hidden", "Invisible", "Input?", "timing src wired?"]
    names += ["Target Specific Data", "G Only Data", "DataNode_Type"]
    state_type = LVType(
        kind=LVTypeKind.CLUSTER,
        underlying_type="Cluster",
        fields=[ClusterField(name=n, type=string) for n in names],
    )
    by_uid = {
        str(timed.nodes[role.replace("_", "-")]): value for role, value in types.items()
    }

    def read(node: object) -> DataNodeState:
        value = by_uid.get(node.id.rsplit("::", 1)[-1])  # type: ignore[attr-defined]
        if value is None:
            return DataNodeState()
        state = dict.fromkeys(unique_names(names), "''")
        state["DataNode_Type"] = value
        return DataNodeState(state, state_type)

    monkeypatch.setattr("lvkit.graph.timed_structure.read_state", read)
