"""The drive lines of a structure, read back into the structure's model.

The text lists a structure's drives frame by frame; the model keeps them by
output tunnel (a case's or event's ``GammaMerge``, a Sequence's or Disable
structure's ``FrameOutputDrive`` list, a loop's count and conditional wires).
Each function here takes the already-parsed frames' drives and rebuilds one
structure family's share, in the order the structure's builder makes it.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from ..models import LVType, TunnelMode
from .border_kind import BorderKind, parse_terminal_word
from .lvnet_grammar import (
    _LVNET_SEQUENCE_LOCAL_UNREADABLE,
    _LVNET_TERMINAL_SEP,
    _LVNET_UNWIRED_KEYWORD,
)
from .lvnet_parse import (
    DriveKind,
    ParsedDrive,
    ParsedFrame,
    ParsedScope,
    ParsedStructureTerminal,
)
from .lvnet_quoted import unescape_lvnet_string
from .lvnet_reconstruct_common import (
    HandleTarget,
    LvnetReconstructError,
    parse_source_token,
    require_netref,
    structure_terminal,
    unwired_default,
)
from .lvnet_structure_write import (
    SEQUENCE_LOCAL_WORD,
    SHIFT_REGISTER_WORD,
    TUNNEL_WORD,
)
from .netlist_models import (
    DefaultValue,
    EtaMerge,
    ForLoopSettings,
    FrameOutputDrive,
    GammaCase,
    GammaMerge,
    MuMerge,
    NetRef,
    ScopeOutput,
    ScopeTerminal,
    SequenceLocalDrive,
    SequenceLocalUnreadable,
    StructureTerminal,
    TimedLoopSettings,
    TunnelModeSetting,
    TunnelType,
    WhileLoopSettings,
)
from .netref_text import terminal_word_of
from .structure_terminal_types import fixed_terminal_type
from .structure_words import FOR_LOOP_WORD, LOOP_WORDS

Registry = dict[str, HandleTarget]
FrameDrive = SequenceLocalDrive | SequenceLocalUnreadable | FrameOutputDrive
Tunnels = dict[tuple[str, str], TunnelType]


def _direction(terminal: ParsedStructureTerminal) -> str:
    """``"in"`` or ``"out"``: a ``tunnel`` says it with its id (``in0``, ``out0``),
    a shift register is an input, a sequence local a value the structure supplies."""
    if terminal.head == TUNNEL_WORD:
        return "out" if terminal.id.startswith("out") else "in"
    if terminal.head == SHIFT_REGISTER_WORD:
        return "in"
    return "out" if terminal.head == SEQUENCE_LOCAL_WORD else terminal.head


def declared_tunnel_types(
    scope: ParsedScope, attach: Callable[[str], LVType | None]
) -> dict[tuple[str, str], TunnelType]:
    """The type each Terminal line of the structure declares, by ``(direction,
    id)``."""
    return {
        (_direction(t), t.id): TunnelType(t.type, attach(t.type))
        for t in scope.terminals
    }


# The input terminals whose own line has no source: a wire line in the body wires
# them (``condition``), or the reader joins them from ownership (``timing``).
_WIRED_IN_THE_BODY = frozenset({BorderKind.CONDITION, BorderKind.TIMING})
_MODE_OF_SETTING = {
    TunnelModeSetting.INDEXING: TunnelMode.INDEXING,
    TunnelModeSetting.CONCATENATING: TunnelMode.CONCATENATING,
}
_INIT_BACK_RE = re.compile(r"^shift(\d+)-init-back(\d+)$")
_SHIFT_NEXT_RE = re.compile(r"^shift(\d+)-next$")
_OUT_CONDITION_RE = re.compile(r"^out(\d+)-condition$")


def _loop_mode(terminal: ParsedStructureTerminal) -> TunnelMode | None:
    """A loop tunnel's mode: what its line states, else the mode that is not
    written (Last Value for an output, pass-through for an input)."""
    if terminal.head != TUNNEL_WORD:
        return None
    if terminal.settings.mode is not None:
        return _MODE_OF_SETTING[terminal.settings.mode]
    return (
        TunnelMode.LAST_VALUE
        if _direction(terminal) == "out"
        else TunnelMode.PASSTHROUGH
    )


def _source(
    terminal: ParsedStructureTerminal, registry: Registry, lv_type: LVType | None
) -> NetRef | DefaultValue | None:
    if terminal.driver is not None:
        return parse_source_token(terminal.driver, registry, lv_type)
    if terminal.default is not None:
        return unwired_default(terminal.default, lv_type)
    return None


def _init_back_sources(
    scope: ParsedScope, registry: Registry, lv_types: dict[int, LVType | None]
) -> dict[int, list[NetRef | DefaultValue]]:
    """The wires into each stacked shift register's extra left elements, in order
    of their ``init-back<J>``."""
    found: dict[int, dict[int, NetRef | DefaultValue]] = {}
    for d in scope.init_back:
        m = _INIT_BACK_RE.match(d.net.split(_LVNET_TERMINAL_SEP, 1)[1])
        if m is None:
            raise LvnetReconstructError(f"not an init-back wire: {d.net!r}")
        k, j = int(m[1]), int(m[2])
        found.setdefault(k, {})[j] = parse_source_token(
            d.source, registry, lv_types.get(k)
        )
    return {k: [by_j[j] for j in sorted(by_j)] for k, by_j in found.items()}


def scope_terminals(
    scope: ParsedScope, registry: Registry, attach: Callable[[str], LVType | None]
) -> list[ScopeTerminal]:
    """The structure's Terminal lines as the model keeps them."""
    is_loop = scope.kind in LOOP_WORDS
    shift_types = {
        int(t.id.removeprefix("shift")): attach(t.type)
        for t in scope.terminals
        if t.head == "shift-register"
    }
    back = _init_back_sources(scope, registry, shift_types)
    terminals: list[ScopeTerminal] = []
    for t in scope.terminals:
        parsed = parse_terminal_word(t.id, scope.kind)
        if parsed is None:
            raise LvnetReconstructError(
                f"{t.id!r} is not a terminal of a {scope.kind}: {t.head} {t.id} : "
                f"{t.type}"
            )
        kind, ordinal, _ = parsed
        lv_type = attach(t.type)
        source = _source(t, registry, lv_type)
        if source is None and _direction(t) == "in" and kind not in _WIRED_IN_THE_BODY:
            raise LvnetReconstructError(
                f"{t.head} {t.id} of {scope.kind}#{scope.uid} has no "
                f"'= <source>' and is not 'unwired'"
            )
        terminals.append(
            ScopeTerminal(
                net=StructureTerminal(scope.uid, kind, ordinal),
                direction=_direction(t),
                declared=TunnelType(t.type, lv_type),
                hidden=t.settings.hidden,
                source=source,
                mode=_loop_mode(t) if is_loop else None,
                conditional=t.settings.conditional,
                frame=t.settings.frame,
                depth=(t.settings.depth or 1)
                if kind is BorderKind.SHIFT_REGISTER
                else 1,
                back=tuple(back.get(ordinal or 0, ()))
                if kind is BorderKind.SHIFT_REGISTER
                else (),
            )
        )
    return _with_hidden_loop_terminals(scope, terminals) if is_loop else terminals


def _hidden_head(
    scope: ParsedScope, kind: BorderKind, direction: str, word: str, *, wired: bool
) -> ScopeTerminal:
    """A loop terminal terse text leaves out because it is hidden: present, hidden,
    unwired (a count terminal takes the type's default)."""
    lv_type = fixed_terminal_type(word)
    assert lv_type is not None
    return ScopeTerminal(
        net=StructureTerminal(scope.uid, kind, None),
        direction=direction,
        declared=TunnelType(lv_type.type_descriptor(), lv_type),
        hidden=True,
        source=unwired_default("unwired", lv_type) if wired else None,
    )


def _with_hidden_loop_terminals(
    scope: ParsedScope, terminals: list[ScopeTerminal]
) -> list[ScopeTerminal]:
    """A loop's terminals with the ones terse text omits as hidden put back: ``N``
    (a For Loop) and ``i`` always exist, ``P`` exactly when ``parallel=True``,
    ``condition`` when the header says ``stop``. They come first, in the order the
    writer declares them."""
    settings = scope.settings
    is_for = scope.kind == FOR_LOOP_WORD
    parallel = isinstance(settings, ForLoopSettings) and settings.parallel
    stops = isinstance(
        settings, ForLoopSettings | WhileLoopSettings | TimedLoopSettings
    ) and (settings.stop is not None)
    wanted = [
        (is_for, BorderKind.COUNT, "in", "N", True),
        (parallel, BorderKind.PARALLEL_INSTANCES, "in", "P", True),
        (stops, BorderKind.CONDITION, "in", "condition", False),
        (True, BorderKind.ITERATION, "out", "i", False),
    ]
    head: list[ScopeTerminal] = []
    for needed, kind, direction, word, wired in wanted:
        if not needed:
            continue
        found = next((t for t in terminals if t.net.kind is kind), None)
        head.append(
            found
            if found is not None
            else _hidden_head(scope, kind, direction, word, wired=wired)
        )
    head_kinds = {t.net.kind for t in head}
    timing = [t for t in terminals if t.net.kind is BorderKind.TIMING]
    rest = (
        t
        for t in terminals
        if t.net.kind not in head_kinds and t.net.kind is not BorderKind.TIMING
    )
    return [*timing, *head, *rest]


def loop_outputs(
    scope: ParsedScope, terminals: Sequence[ScopeTerminal], registry: Registry
) -> tuple[list[ScopeOutput], NetRef | None, bool]:
    """A loop's ``(outputs, condition, has a condition line)``: the shift registers'
    next values and the output tunnels' values, in the order the builder makes
    them (every register, then every tunnel), from the wire lines after the
    body."""
    nexts: dict[int, str] = {}
    values: dict[int, str] = {}
    out_conditions: dict[int, str] = {}
    condition: NetRef | None = None
    has_condition = False
    for d in scope.drives:
        word = d.net.split(_LVNET_TERMINAL_SEP, 1)[1]
        if d.kind is DriveKind.LOOP_CONDITION:
            has_condition = True
            if d.source != _LVNET_UNWIRED_KEYWORD:
                condition = require_netref(
                    parse_source_token(
                        d.source, registry, fixed_terminal_type("condition")
                    )
                )
        elif d.kind is DriveKind.SHIFT_NEXT:
            nexts[int(_SHIFT_NEXT_RE.match(word)[1])] = d.source  # type: ignore[index]
        elif d.kind is DriveKind.OUTPUT_CONDITION:
            out_conditions[int(_OUT_CONDITION_RE.match(word)[1])] = d.source  # type: ignore[index]
        elif d.kind is DriveKind.OUTPUT:
            net = structure_terminal(d.net)
            values[net.ordinal or 0] = d.source
        else:
            raise LvnetReconstructError(
                f"unrecognized wire line in a {scope.kind} body: {d.net!r}"
            )
    outputs: list[ScopeOutput] = []
    for t in terminals:
        if t.net.kind is BorderKind.SHIFT_REGISTER:
            k = t.net.ordinal or 0
            outputs.append(
                MuMerge(
                    net=t.net,
                    recur=require_netref(
                        parse_source_token(nexts[k], registry, t.declared.lv_type)
                    )
                    if k in nexts
                    else None,
                )
            )
    for t in terminals:
        if t.net.kind is BorderKind.LOOP_OUTPUT:
            k = t.net.ordinal or 0
            if k not in values:
                raise LvnetReconstructError(
                    f"the output tunnel out{k} of loop {scope.uid} has no wire line"
                )
            outputs.append(
                EtaMerge(
                    net=t.net,
                    value=parse_source_token(values[k], registry, t.declared.lv_type),
                    condition=require_netref(
                        parse_source_token(out_conditions[k], registry)
                    )
                    if k in out_conditions
                    else None,
                )
            )
    return outputs, condition, has_condition


def _tunnel_type(tunnels: Tunnels, direction: str, net: str) -> LVType | None:
    """The type the structure's header declares for the tunnel ``net`` names, or
    None for a net it declares none for."""
    word = terminal_word_of(structure_terminal(net))
    declared = tunnels.get((direction, word)) or tunnels.get(
        ("in" if direction == "out" else "out", word)
    )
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


def check_sequence_local_frames(
    uid: str, terminals: Sequence[ScopeTerminal], outputs: Sequence[ScopeOutput]
) -> None:
    """Each ``sequence-local`` line's ``frame=`` is the frame whose wire line writes
    that local (or says why it cannot be read), and absent when no frame does."""
    wired = {
        o.net: o.position
        for o in outputs
        if isinstance(o, SequenceLocalDrive | SequenceLocalUnreadable)
    }
    for t in terminals:
        if t.net.kind is not BorderKind.SEQUENCE_LOCAL:
            continue
        if t.frame != wired.get(t.net):
            word = terminal_word_of(t.net)
            raise LvnetReconstructError(
                f"{word} of #{uid} says frame={t.frame} but its wire line is in "
                f"frame {wired.get(t.net)}"
            )


def check_outputs_declared(scope: ParsedScope) -> None:
    """Every output tunnel (and an Event Structure's dynamic terminal) a wire line
    drives has its own Terminal line in the structure's block."""
    declared = {t.id for t in scope.terminals}
    drives = [*scope.drives, *(d for f in scope.frames for d in f.drives)]
    for d in drives:
        if d.kind not in (DriveKind.OUTPUT, DriveKind.EVENT_DYNAMIC):
            continue
        word = terminal_word_of(structure_terminal(d.net))
        if word not in declared:
            raise LvnetReconstructError(
                f"{d.net} is driven but {word!r} is not declared in the block of "
                f"{scope.kind}#{scope.uid}"
            )


def case_outputs(
    frames: Sequence[ParsedFrame],
    keys: list[str],
    registry: Registry,
    tunnels: Tunnels,
    selector: NetRef | None = None,
) -> list[ScopeOutput]:
    """A Case structure's output tunnels: one ``GammaMerge`` per net, with the
    source each frame (keyed by ``keys``) drives onto it; ``selector`` is the net
    wired to the case's selector terminal."""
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
        GammaMerge(net=net, selector=selector, cases=cases)
        for net, cases in cases_by_net.items()
    ]


def selector_source(terminals: Sequence[ScopeTerminal]) -> NetRef | None:
    """The net wired to the selector terminal among ``terminals``; ``None`` when it
    is unwired or there is none."""
    source = next(
        (t.source for t in terminals if t.net.kind is BorderKind.SELECTOR), None
    )
    return source if isinstance(source, NetRef) else None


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
