"""Which ``front-panel:`` row a drive line or ``read`` line belongs to.

An indicator's drive line and a control's ``read`` line name their terminal by
its label, ``front-panel::'<label>'``; a terminal whose label another control or
indicator shares also carries its uid (``front-panel::'Rate'#5020 = 3``). A row is
claimed by uid when the text has one, else by label in document order. A line
inside a structure that gives no uid for a shared label cannot say which of the
same-labelled terminals it is for, so that is an error.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

from ..models import LVType
from .lvnet_grammar import _LVNET_UNWIRED_KEYWORD
from .lvnet_parse import ParsedBoundaryTerminal, ParsedIndicatorDrive
from .lvnet_reconstruct_common import (
    HandleTarget,
    LvnetReconstructError,
    control_front_panel_uid,
    control_terminal_uid,
    indicator_type_key,
    parse_source_token,
    require_netref,
)
from .netlist_models import (
    BoundaryOutput,
    NetlistControlRead,
    NetlistIndicatorDrive,
    NetlistInstance,
    NetlistItem,
    NetlistScope,
)
from .netref_text import terminal_key


def _indicator_type(
    item: ParsedIndicatorDrive, registry: dict[str, HandleTarget]
) -> LVType | None:
    """The type the ``front-panel:`` row of the indicator a drive line names
    declares."""
    target = registry.get(indicator_type_key(item.name))
    return target.lv_type if target is not None else None


def indicator_drive_output(
    item: ParsedIndicatorDrive,
    registry: dict[str, HandleTarget],
    *,
    placed: bool,
) -> BoundaryOutput:
    """The indicator a drive line names, with the source it is driven from. Its
    type and caption come from the ``front-panel:`` row it is claimed by."""
    source = (
        None
        if item.source == _LVNET_UNWIRED_KEYWORD
        else require_netref(
            parse_source_token(item.source, registry, _indicator_type(item, registry))
        )
    )
    return BoundaryOutput(
        name=item.name,
        type_descriptor="",
        source=source,
        placed=placed,
        terminal_uid=control_terminal_uid(item.name, item.uid, registry),
        front_panel_uid=control_front_panel_uid(item.name, item.uid, registry),
    )


def walk_items(items: list[NetlistItem]) -> list[NetlistItem]:
    found: list[NetlistItem] = []
    for item in items:
        found.append(item)
        if isinstance(item, NetlistScope):
            for frame in item.frames:
                found.extend(walk_items(frame.body))
    return found


def placed_drives(items: list[NetlistItem]) -> list[BoundaryOutput]:
    """The indicators driven inside a structure, in document order."""
    return [i.output for i in walk_items(items) if isinstance(i, NetlistIndicatorDrive)]


def control_reads(items: list[NetlistItem]) -> list[NetlistControlRead]:
    """The ``read`` lines inside a structure, in document order."""
    return [i for i in walk_items(items) if isinstance(i, NetlistControlRead)]


def _shared(rows: list[ParsedBoundaryTerminal]) -> set[str]:
    counts = Counter(r.name for r in rows)
    return {name for name, n in counts.items() if n > 1}


def claim_indicator_drives(
    rows: list[ParsedBoundaryTerminal], drives: list[BoundaryOutput]
) -> list[BoundaryOutput | None]:
    """For each indicator row, in order, the drive line that is for it (``None``
    when no line is). Every drive must be claimed."""
    unclaimed = list(drives)
    shared = _shared(rows)
    claimed: list[BoundaryOutput | None] = []
    for row in rows:
        if row.uid is None and row.name in shared:
            if any(d.placed and d.name == row.name for d in drives):
                raise LvnetReconstructError(
                    f"{row.name!r} labels several indicators and one is driven "
                    f"inside a structure without a #<uid>: it cannot say which"
                )
        at = next(
            (
                i
                for i, d in enumerate(unclaimed)
                if d.name == row.name and d.front_panel_uid == row.uid
            ),
            None,
        )
        claimed.append(unclaimed.pop(at) if at is not None else None)
    if unclaimed:
        raise LvnetReconstructError(
            f"indicator drive {unclaimed[0].name!r} matches no front-panel "
            f"indicator row"
        )
    return claimed


def check_control_reads(
    rows: list[ParsedBoundaryTerminal], reads: list[NetlistControlRead]
) -> None:
    """Every ``terminal`` node names one control row, and each row is read once. A
    row written without its uid (terse text) is the one control with that label."""
    seen: set[tuple[str, str | None]] = set()
    for read in reads:
        matching = [
            r
            for r in rows
            if r.name == read.name and r.terminal_uid in (None, read.terminal_uid)
        ]
        if not matching:
            raise LvnetReconstructError(
                f"'terminal#{read.terminal_uid}' names no control "
                f"{read.name!r} of the front panel"
            )
        key = (read.name, read.terminal_uid)
        if key in seen:
            raise LvnetReconstructError(f"'terminal#{read.terminal_uid}' appears twice")
        seen.add(key)


def mark_read_outputs(
    body: list[NetlistItem], referenced: set[tuple[str, int | str]]
) -> None:
    """Set ``NetlistOutput.read`` on every instance output the document names as a
    source (``referenced``: the ``terminal_key`` of each)."""
    for item in walk_items(body):
        if isinstance(item, NetlistInstance):
            item.outputs = [
                replace(o, read=terminal_key(o.net) in referenced) for o in item.outputs
            ]
