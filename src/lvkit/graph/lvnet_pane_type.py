"""A connector pane as a type (spec §10.2): ``ConnectorPane{pattern=4815, in
'error in (no error)'@8 : Error, out 'error out'@0 : Error}``.

The item of a pane is the ``uses:`` connector-pane line's own form
(``lvnet_pane_item``), ordered the way ``uses:`` orders a callee's pane (inputs,
then outputs, each in ``interface_order.ordered_interface``'s order). The pattern
is the pane's pattern id; the slot count, the unused slots and ``HasThrall`` are
derived, so they are not written.
"""

from __future__ import annotations

from collections.abc import Callable

from ..models import LVType, LVTypeKind, PaneSlot, Terminal, TerminalDirection
from ..parser.models import ParsedWiringRule
from .interface_order import WiringRequirement, ordered_interface
from .lvnet_lex import find_top_level, keyword_part, split_type_prefix
from .lvnet_pane_item import (
    DYNAMIC_DISPATCH_WORD,
    REQUIREMENT_WORDS,
    PaneItem,
    follows_text,
    front_panel_token,
    item_text,
    read_pane_item,
)
from .lvnet_quoted import LvnetParseError
from .type_words import FUNCTION_NAME as FUNCTION_NAME
from .type_words import PANE_WORD as PANE_WORD

PATTERN_KEY = "pattern"

_REQUIREMENT_BY_RULE = {
    int(ParsedWiringRule.REQUIRED): REQUIREMENT_WORDS[WiringRequirement.REQUIRED],
    int(ParsedWiringRule.OPTIONAL): REQUIREMENT_WORDS[WiringRequirement.OPTIONAL],
}
_RULE_BY_WORD = {word: rule for rule, word in _REQUIREMENT_BY_RULE.items()}


def _requirement_word(slot: PaneSlot) -> str | None:
    """The word of a slot's requirement: recommended (LabVIEW's default) has none,
    and a dynamic-dispatch terminal's word says its requirement too."""
    if slot.dynamic_dispatch:
        return DYNAMIC_DISPATCH_WORD
    return _REQUIREMENT_BY_RULE.get(slot.wiring_rule)


def _direction(slot: PaneSlot) -> TerminalDirection:
    return TerminalDirection.OUTPUT if slot.is_output else TerminalDirection.INPUT


def _in_pane_order(lv_type: LVType) -> list[PaneSlot]:
    """The used slots of ``lv_type``'s pane, inputs then outputs, each group in
    the order ``uses:`` lists a callee's terminals."""
    by_index = {slot.index: slot for slot in lv_type.pane or ()}
    ordered: list[PaneSlot] = []
    for direction in (TerminalDirection.INPUT, TerminalDirection.OUTPUT):
        terminals = [
            Terminal(
                id=str(slot.index),
                index=slot.index,
                direction=direction,
                lv_type=slot.type,
                wiring_rule=slot.wiring_rule,
            )
            for slot in by_index.values()
            if _direction(slot) == direction
        ]
        ordered.extend(
            by_index[t.index]
            for t in ordered_interface(terminals, direction.value, lv_type.pane_pattern)
        )
    return ordered


def pane_text(lv_type: LVType, write_type: Callable[[LVType], str]) -> str:
    """``ConnectorPane{pattern=<id>, <item>, …}`` for a Function type;
    ``write_type`` writes a slot's type."""
    parts = []
    if lv_type.pane_pattern is not None:
        parts.append(f"{PATTERN_KEY}={lv_type.pane_pattern}")
    if lv_type.pane is None:
        return _braced(parts) if parts else PANE_WORD
    for slot in _in_pane_order(lv_type):
        token = (
            f"@{slot.index}"
            if slot.name is None
            else front_panel_token(slot.name, None, slot.index)
        )
        parts.append(
            item_text(
                _direction(slot).value,
                token,
                write_type(slot.type),
                _requirement_word(slot),
            )
            + follows_text(slot.follows)
        )
    return _braced(parts)


def _braced(parts: list[str]) -> str:
    return f"{PANE_WORD}{{{', '.join(parts)}}}"


def _slot(item: PaneItem, read_type: Callable[[str], LVType | None]) -> PaneSlot:
    slot_type = read_type(item.type)
    if slot_type is None:
        raise LvnetParseError(f"a connector-pane item has a type: {item.type!r}")
    is_output = item.direction == "output"
    if item.requirement == DYNAMIC_DISPATCH_WORD:
        rule = ParsedWiringRule.DYNAMIC_DISPATCH
    elif item.requirement is None:
        rule = ParsedWiringRule.RECOMMENDED
    else:
        rule = ParsedWiringRule(_RULE_BY_WORD[item.requirement])
    return PaneSlot(
        item.index,
        is_output,
        slot_type,
        item.label,
        item.requirement == DYNAMIC_DISPATCH_WORD,
        item.follows,
        int(rule),
    )


def read_pane(parts: list[str], read_type: Callable[[str], LVType | None]) -> LVType:
    """The Function type ``ConnectorPane{<parts>}`` says: an optional
    ``pattern=<id>``, then the items; the slots come back in slot order."""
    pattern: int | None = None
    slots: list[PaneSlot] = []
    for part in parts:
        pair = keyword_part(part)
        if pair is not None and pair[0] == PATTERN_KEY:
            if pattern is not None or not pair[1].isdigit():
                raise LvnetParseError(f"a pane has one numeric pattern: {parts!r}")
            pattern = int(pair[1])
        elif pair is not None or find_top_level(part, " ") == -1:
            raise LvnetParseError(f"not a connector-pane part: {part!r}")
        else:
            slots.append(_slot(read_pane_item(part, split_type_prefix), read_type))
    slots.sort(key=lambda slot: slot.index)
    return LVType(
        kind=LVTypeKind.PRIMITIVE,
        underlying_type=FUNCTION_NAME,
        pane=tuple(slots),
        pane_pattern=pattern,
    )
