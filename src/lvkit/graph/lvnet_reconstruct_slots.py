"""A subVI call's unused connector-pane slots, rebuilt from the pattern (spec §3,
§7a).

Verbose text does not write a call's unwired ``Void`` terminal: the pattern its
``uses:`` entry states (or its own ``pattern=``) gives every slot of the callee's
pane, and a slot the call does not write is an unwired ``Void`` input.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..connector_pane_geometry import get_pattern
from .lvnet_drives import VOID_TYPE
from .lvnet_grammar import _LVNET_UNWIRED_KEYWORD
from .lvnet_reconstruct_common import LvnetReconstructError, unwired_default
from .lvnet_type_read import TypeTable
from .lvnet_uses_block import ParsedDependency
from .netlist_models import DependencyKind, NetlistTerminalBinding


def uses_entry_patterns(uses: Iterable[ParsedDependency]) -> dict[str, int]:
    """The pattern of each subVI ``uses:`` entry, by its identity. Entries of one
    identity (the saved copies of a ``.vim``) state one pattern."""
    patterns: dict[str, int] = {}
    for entry in uses:
        if entry.kind != DependencyKind.SUBVI.lvnet_word or entry.pattern is None:
            continue
        if patterns.setdefault(entry.qualified, entry.pattern) != entry.pattern:
            raise LvnetReconstructError(
                f"the 'uses:' entries of {entry.qualified!r} state different "
                f"patterns ({patterns[entry.qualified]} and {entry.pattern}): a "
                f"call cannot tell which one is its own"
            )
    return patterns


def unused_slots(
    pattern_id: int,
    written: Iterable[int | None],
    inputs: list[NetlistTerminalBinding],
    types: TypeTable,
) -> list[NetlistTerminalBinding]:
    """``inputs`` of a call with the unwired ``Void`` input of every slot of pattern
    ``pattern_id`` that ``written`` (the slots its terminal lines name) leaves out,
    each at its slot's place. A call whose lines name no slot keeps its inputs."""
    slots = list(written)
    if any(index is None for index in slots):
        return inputs
    pattern = get_pattern(pattern_id)
    if pattern is None:
        raise LvnetReconstructError(
            f"connector-pane pattern {pattern_id} is not in the pattern table"
        )
    void = types.read(VOID_TYPE)
    missing = [
        NetlistTerminalBinding(
            name=None,
            type=VOID_TYPE,
            net=None,
            default=unwired_default(_LVNET_UNWIRED_KEYWORD, void),
            lv_type=void,
            index=cell.index,
        )
        for cell in pattern.cells
        if cell.index not in slots
    ]
    return sorted([*inputs, *missing], key=lambda b: b.index or 0)
