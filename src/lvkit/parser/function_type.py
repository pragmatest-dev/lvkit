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
from .link_table import LinkTableVersion
from .pool_reader import PoolError, read_var_size

# Function flags that add fields after the slot lists; their layout is not read.
_FUNCTION_EXTRA_FIELD_FLAGS = 0x0800 | 0x8000

# The first versions (beta stage) that store a pane's ``hasThrall`` word, and
# that number the slots a slot follows from 1 (older: from 0).
_HAS_THRALL_SINCE = (8, 0, 0, 3)
_THRALL_FROM_ONE_SINCE = (8, 2, 0, 3)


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


def read_function_body(
    body: bytes, version: LinkTableVersion | None = None
) -> FunctionBody:
    """``u16`` slot count, a ``u16`` TD index per slot, ``u16`` function flags,
    ``u16`` pattern, a ``u16`` flags word per slot, ``u16`` ``hasThrall`` and,
    when it is not zero, per slot the 1-based numbers of the slots it follows
    (one byte each, ended by a zero). Raises ``PoolError`` for a body that does
    not follow this.

    ``version`` is the saving version of the VI the body is from. The
    ``hasThrall`` word is stored from 8.0 on, and the slot numbers after it
    count from 1 from 8.2 on (before: from 0). ``None`` reads the 8.2 and newer
    layout: the pools without a version (Variant, flat type, error ring, Call
    Library) exist only in files newer than 8.6.1."""
    counted = read_var_size(body, 0)
    if counted is None:
        raise PoolError("its body is shorter than its type's layout")
    count, slots_at = counted
    function_flags_at = slots_at + 2 * count
    if function_flags_at + 4 + 2 * count > len(body):
        raise PoolError("its body is shorter than its type's layout")
    slots = list(struct.unpack_from(f">{count}H", body, slots_at))
    (function_flags, pattern) = struct.unpack_from(">HH", body, function_flags_at)
    flags = list(struct.unpack_from(f">{count}H", body, function_flags_at + 4))
    if function_flags & _FUNCTION_EXTRA_FIELD_FLAGS:
        raise PoolError("its function flags add fields that are not read")
    pos = function_flags_at + 4 + 2 * count
    has_thrall = 0
    if version is None or version.at_least(*_HAS_THRALL_SINCE):
        if pos + 2 > len(body):
            raise PoolError("its body is shorter than its type's layout")
        (has_thrall,) = struct.unpack_from(">H", body, pos)
        pos += 2
    number_offset = (
        1 if version is None or version.at_least(*_THRALL_FROM_ONE_SINCE) else 0
    )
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
                listed.append(number - number_offset)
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
