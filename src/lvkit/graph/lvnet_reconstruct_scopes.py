"""The drive lines of a structure, read back into the structure's model.

The text lists a structure's drives frame by frame; the model keeps them by
output tunnel (a case's or event's ``GammaMerge``, a Sequence's or Disable
structure's ``FrameOutputDrive`` list, a loop's count and conditional wires).
Each function here takes the already-parsed frames' drives and rebuilds one
structure family's share, in the order the structure's builder makes it.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace

from ..models import DisableStructureKind, LVType
from .lvnet_grammar import (
    _LVNET_LOOP_CONDITION_TERMINAL,
    _LVNET_LOOP_COUNT_TERMINAL,
    _LVNET_SEQUENCE_LOCAL_UNREADABLE,
    _LVNET_UNWIRED,
    _TUNNEL_INPUT_NAME_RE,
    _TUNNEL_OUTPUT_NAME_RE,
)
from .lvnet_parse import (
    DriveKind,
    ParsedDrive,
    ParsedFrame,
    ParsedScope,
)
from .lvnet_quoted import unescape_lvnet_string
from .lvnet_reconstruct_common import (
    HandleTarget,
    LvnetReconstructError,
    parse_source_token,
    require_netref,
    structure_terminal,
)
from .netlist_models import (
    FrameOutputDrive,
    GammaCase,
    GammaMerge,
    NetRef,
    ScopeOutput,
    SequenceLocalDrive,
    SequenceLocalUnreadable,
    StructureInput,
    StructureTerminal,
    TunnelType,
)
from .netref_text import terminal_word_of
from .structure_terminal_types import fixed_terminal_type

Registry = dict[str, HandleTarget]
FrameDrive = SequenceLocalDrive | SequenceLocalUnreadable | FrameOutputDrive
Tunnels = dict[tuple[str, str], TunnelType]


def declared_tunnel_types(
    scope: ParsedScope, attach: Callable[[str], LVType | None]
) -> dict[tuple[str, str], TunnelType]:
    """The type each tunnel the structure's header declares (``out1``, ``in0``) is
    declared with, by ``(direction, name)``."""
    declared: dict[tuple[str, str], TunnelType] = {}
    for d in scope.declared:
        assert d.name is not None  # a tunnel declaration is named by its id
        declared[(d.direction, d.name)] = TunnelType(d.type, attach(d.type))
    return declared


def with_declared_types(
    outputs: list[ScopeOutput],
    inputs: list[StructureInput],
    declared: dict[tuple[str, str], TunnelType],
) -> tuple[list[ScopeOutput], list[StructureInput]]:
    """``outputs`` and ``inputs`` with the type their tunnel is declared with. A
    tunnel the text drives but does not declare is an error."""

    def declared_type(direction: str, net: StructureTerminal) -> TunnelType:
        name = terminal_word_of(net)
        key = (direction, name)
        if key not in declared:
            raise LvnetReconstructError(
                f"the {direction} tunnel {name!r} of structure "
                f"{net.structure_uid!r} is not declared under its "
                f"structure's header (§8)"
            )
        return declared[key]

    typed: list[ScopeOutput] = [
        replace(o, tunnel_type=declared_type("out", o.net))
        if isinstance(o, GammaMerge | FrameOutputDrive)
        and _TUNNEL_OUTPUT_NAME_RE.match(terminal_word_of(o.net))
        else o
        for o in outputs
    ]
    return typed, [
        replace(i, tunnel_type=declared_type("in", i.net))
        if _TUNNEL_INPUT_NAME_RE.match(terminal_word_of(i.net))
        else i
        for i in inputs
    ]


def structure_input(
    drive: ParsedDrive, registry: Registry, tunnels: Tunnels
) -> StructureInput:
    """A structure's opening ``<kind>_<uid>::in<K>`` / ``::timeout`` /
    ``::dynamic`` line."""
    return StructureInput(
        net=structure_terminal(drive.net),
        value=require_netref(
            parse_source_token(
                drive.source,
                registry,
                fixed_terminal_type(terminal_word_of(structure_terminal(drive.net)))
                or _tunnel_type(tunnels, "in", drive.net),
            )
        ),
    )


def disabled_frame_value(label: str, kind: DisableStructureKind) -> str:
    """A Disable frame's value from its header label: a Conditional Disable
    frame's label is its symbol condition, a string literal."""
    if kind is DisableStructureKind.CONDITIONAL and label.startswith('"'):
        return unescape_lvnet_string(label)
    return label


def _tunnel_type(tunnels: Tunnels, direction: str, net: str) -> LVType | None:
    """The type the structure's header declares for the tunnel ``net`` names, or
    None for a net it declares none for."""
    declared = tunnels.get((direction, terminal_word_of(structure_terminal(net))))
    return declared.lv_type if declared is not None else None


def _frame_output_drive(
    drive: ParsedDrive, frame: str, position: int, registry: Registry, tunnels: Tunnels
) -> FrameOutputDrive:
    return FrameOutputDrive(
        net=structure_terminal(drive.net),
        frame=frame,
        value=require_netref(
            parse_source_token(
                drive.source, registry, _tunnel_type(tunnels, "out", drive.net)
            )
        ),
        position=position,
    )


def _in_tunnel_order(drives: Sequence[FrameDrive]) -> list[ScopeOutput]:
    """The per-frame drives in the order the structure's builder makes them:
    sequence locals, then output tunnels; each by the number ending its net,
    then by frame position. The text lists them frame by frame."""

    def key(drive: FrameDrive) -> tuple[int, int, int]:
        return (
            int(isinstance(drive, FrameOutputDrive)),
            drive.net.ordinal or 0,
            drive.position,
        )

    return list(sorted(drives, key=key))


def _sequence_local_unreadable_reason(source: str) -> str | None:
    """The reason in a sequence-local drive written as ``(sequence local
    unreadable "<reason>")``, or ``None`` for an ordinary source."""
    prefix = f'({_LVNET_SEQUENCE_LOCAL_UNREADABLE} "'
    text = source.lstrip()
    if not (text.startswith(prefix) and text.endswith(")")):
        return None
    return unescape_lvnet_string(text[len(prefix) - 1 : -1])


def sequence_outputs(
    frames: Sequence[ParsedFrame],
    values: list[str],
    registry: Registry,
    tunnels: Tunnels,
) -> list[ScopeOutput]:
    """A Sequence's sequence locals and frame output drives; ``values`` is each
    frame's value."""
    drives: list[FrameDrive] = []
    for position, (frame, value) in enumerate(zip(frames, values, strict=True)):
        for d in frame.drives:
            reason = _sequence_local_unreadable_reason(d.source)
            if reason is not None:
                drives.append(
                    SequenceLocalUnreadable(
                        net=structure_terminal(d.net),
                        frame=value,
                        reason=reason,
                        position=position,
                    )
                )
            elif d.kind is DriveKind.SEQUENCE_LOCAL:
                drives.append(
                    SequenceLocalDrive(
                        net=structure_terminal(d.net),
                        frame=value,
                        value=require_netref(parse_source_token(d.source, registry)),
                        position=position,
                    )
                )
            else:
                drives.append(
                    _frame_output_drive(d, value, position, registry, tunnels)
                )
    return _in_tunnel_order(drives)


def case_outputs(
    frames: Sequence[ParsedFrame],
    keys: list[str],
    registry: Registry,
    tunnels: Tunnels,
) -> list[ScopeOutput]:
    """A Case structure's output tunnels: one ``GammaMerge`` per net, with the
    source each frame (keyed by ``keys``) drives onto it."""
    cases_by_net: dict[StructureTerminal, list[GammaCase]] = {}
    for position, (frame, key) in enumerate(zip(frames, keys, strict=True)):
        for d in frame.drives:
            cases_by_net.setdefault(structure_terminal(d.net), []).append(
                GammaCase(
                    frame_key=key,
                    source=parse_source_token(
                        d.source, registry, _tunnel_type(tunnels, "out", d.net)
                    ),
                    position=position,
                )
            )
    return [
        GammaMerge(net=net, selector=None, cases=cases)
        for net, cases in cases_by_net.items()
    ]


def event_outputs(
    frames: Sequence[ParsedFrame],
    labels: list[str],
    registry: Registry,
    tunnels: Tunnels,
) -> list[ScopeOutput]:
    """An Event Structure's output tunnels (a ``GammaMerge`` each) followed by the
    frames that drive the dynamic pair's right terminal."""
    dynamic = [
        _frame_output_drive(d, label, position, registry, tunnels)
        for position, (frame, label) in enumerate(zip(frames, labels, strict=True))
        for d in frame.drives
        if d.kind is DriveKind.EVENT_DYNAMIC
    ]
    scope_outputs = case_outputs(
        [
            ParsedFrame(
                label=f.label,
                drives=tuple(
                    d for d in f.drives if d.kind is not DriveKind.EVENT_DYNAMIC
                ),
            )
            for f in frames
        ],
        labels,
        registry,
        tunnels,
    )
    return [*scope_outputs, *dynamic]


class LoopWires:
    """What a loop's body-level drive lines say: its structure inputs, the
    count wire (``count``), the conditional-terminal wire (``selector``,
    ``None`` for ``?``) and whether the line is present."""

    def __init__(
        self, scope: ParsedScope, registry: Registry, tunnels: Tunnels
    ) -> None:
        self.inputs: list[StructureInput] = []
        self.count: NetRef | None = None
        self.selector: NetRef | None = None
        self.has_condition = False
        self.structure_uid: str | None = None
        for d in scope.drives:
            if d.kind is DriveKind.STRUCTURE_INPUT:
                self.inputs.append(structure_input(d, registry, tunnels))
                continue
            if d.kind not in (DriveKind.LOOP_COUNT, DriveKind.LOOP_CONDITION):
                raise LvnetReconstructError(
                    f"unrecognized drive line in a {scope.kind} body: {d.net!r}"
                )
            self.structure_uid = self.structure_uid or d.structure_uid
            if d.kind is DriveKind.LOOP_COUNT:
                self.count = require_netref(
                    parse_source_token(
                        d.source,
                        registry,
                        fixed_terminal_type(_LVNET_LOOP_COUNT_TERMINAL),
                    )
                )
                continue
            self.has_condition = True
            if d.source != _LVNET_UNWIRED:
                self.selector = require_netref(
                    parse_source_token(
                        d.source,
                        registry,
                        fixed_terminal_type(_LVNET_LOOP_CONDITION_TERMINAL),
                    )
                )
