"""The connector-pane (Function) type, for both file formats.

A Function descriptor lists a pane's slots: per slot the index of its type, a
flags word (direction, wiring rule, dynamic dispatch) and the slots it follows,
plus the pane's stored pattern. LabVIEW 8 and older read it from the pool in
``td_pool`` and LabVIEW 9 and newer from the consolidated pool in
``type_mapping``; both build the pane's ``LVType`` here.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from ..models import LVType, LVTypeKind, PaneSlot
from .flags import (
    CONPANE_FLAG_DYNAMIC_DISPATCH,
    CONPANE_FLAG_OUTPUT,
    get_wiring_rule,
    pattern_id_of,
)
from .pool_reader import PoolError, read_var_size

# Function flags that add fields after the slot lists; their layout is not read.
_FUNCTION_EXTRA_FIELD_FLAGS = 0x0800 | 0x8000


def conpane_slots(body: bytes) -> tuple[list[int], list[int] | None]:
    """The Function descriptor's TD index per slot, and its flags word per slot
    (None when the body ends before them)."""
    counted = read_var_size(body, 0)
    if counted is None:
        return [], None
    nslots, pos = counted
    slots: list[int] = []
    for _ in range(nslots):
        if pos + 2 > len(body):
            return slots, None
        slots.append(struct.unpack_from(">H", body, pos)[0])
        pos += 2
    pos += 4  # function flags and pattern
    if pos + 2 * nslots > len(body):
        return slots, None
    flags = list(struct.unpack_from(f">{nslots}H", body, pos))
    return slots, flags


@dataclass(frozen=True)
class FunctionBody:
    """A Function descriptor's body: per slot the TD index, the flags word and
    the slots of the pane it follows; the pane's stored pattern; and the offset
    where the body's label starts."""

    slot_refs: list[int]
    slot_flags: list[int]
    thrall_sources: list[tuple[int, ...]]
    pattern: int
    end: int


def read_function_body(body: bytes) -> FunctionBody:
    """``u16`` slot count, a ``u16`` TD index per slot, ``u16`` function flags,
    ``u16`` pattern, a ``u16`` flags word per slot, ``u16`` ``hasThrall`` and,
    when it is not zero, per slot the 1-based numbers of the slots it follows
    (one byte each, ended by a zero). Raises ``PoolError`` for a body that does
    not follow this."""
    slots, flags = conpane_slots(body)
    if flags is None:
        raise PoolError("its body is shorter than its type's layout")
    count = len(slots)
    counted = read_var_size(body, 0)
    assert counted is not None
    function_flags_at = counted[1] + 2 * count
    (function_flags, pattern) = struct.unpack_from(">HH", body, function_flags_at)
    if function_flags & _FUNCTION_EXTRA_FIELD_FLAGS:
        raise PoolError("its function flags add fields that are not read")
    pos = function_flags_at + 4 + 2 * count
    if pos + 2 > len(body):
        raise PoolError("its body is shorter than its type's layout")
    (has_thrall,) = struct.unpack_from(">H", body, pos)
    pos += 2
    sources: list[tuple[int, ...]] = [() for _ in range(count)]
    if has_thrall:
        for slot in range(count):
            listed: list[int] = []
            while True:
                if pos >= len(body):
                    raise PoolError("its body is shorter than its type's layout")
                number = body[pos]
                pos += 1
                if number == 0:
                    break
                listed.append(number - 1)
            sources[slot] = tuple(listed)
    return FunctionBody(slots, flags, sources, pattern, pos)


def pane_slot(
    index: int,
    flags: int,
    slot_type: LVType | None,
    label: str | None,
    follows: tuple[int, ...],
) -> PaneSlot | None:
    """The terminal a connector-pane slot stands for: its direction, wiring rule
    and dynamic-dispatch mark from the slot's ``flags``. None for an empty slot
    (one of Void type)."""
    if slot_type is None or slot_type.underlying_type == "Void":
        return None
    return PaneSlot(
        index,
        bool(flags & CONPANE_FLAG_OUTPUT),
        slot_type,
        label or None,
        bool(flags & CONPANE_FLAG_DYNAMIC_DISPATCH),
        follows,
        int(get_wiring_rule(flags)),
    )


def function_lvtype(slots: list[PaneSlot], stored_pattern: int | None) -> LVType:
    """The type of a connector pane: its used terminals and, when the descriptor
    stores one, its pattern id."""
    return LVType(
        kind=LVTypeKind.PRIMITIVE,
        underlying_type="Function",
        pane=tuple(slots),
        pane_pattern=(
            None if stored_pattern is None else pattern_id_of(stored_pattern)
        ),
    )
