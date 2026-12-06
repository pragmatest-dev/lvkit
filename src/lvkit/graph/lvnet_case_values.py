"""The values of a case frame as the lvnet text states them (spec §8.2): the header
``case 3 'Tool', default:`` lists the stored selector values and ranges, comma
separated, with the keyword ``default`` last on the Default case.

``case_entries`` states each value the way the file stores it: a number, a range
``a..b`` (open ``..b`` / ``a..``), an enum or ring value by its number then its
item's name (``3 'Tool'``), a string and a string range quoted (``"a".."c"``), a
Boolean, and for an error cluster ``no-error`` / ``error`` and the listed codes.
``case_header`` and ``read_case_header`` write and read the line's text between
``case `` and ``:``; an entry is kept as text, one for each value.
"""

from __future__ import annotations

from collections.abc import Callable

from ..models import CaseFrame, LVType, LVTypeKind, SelectorRange
from ..string_literal import quote_name
from .lvnet_grammar import _LVNET_BLOCK_OPEN, _LVNET_DEFAULT_KEYWORD
from .lvnet_lex import split_top_level
from .lvnet_scalar import lvnet_literal_token
from .op_walk import error_code_ranges, is_string_selector
from .selector_text import RANGE_SEPARATOR

NO_ERROR_WORD = "no-error"
ERROR_WORD = "error"
ENTRY_SEPARATOR = ", "
CASE_FRAME_WORD = "case"
_Bound = Callable[[int], str]


def _range_text(selector: SelectorRange, bound: _Bound) -> str:
    """One stored range: ``5``, ``7..9``, ``..9``, ``7..`` or ``..``."""
    if selector.open_start and selector.open_end:
        return RANGE_SEPARATOR
    if selector.open_start:
        return f"{RANGE_SEPARATOR}{bound(selector.end)}"
    if selector.open_end:
        return f"{bound(selector.start)}{RANGE_SEPARATOR}"
    if selector.is_single:
        return bound(selector.start)
    return f"{bound(selector.start)}{RANGE_SEPARATOR}{bound(selector.end)}"


def _number(value: int) -> str:
    return str(value)


def _item_bound(names: dict[int, str]) -> _Bound:
    """A bound of an enum or ring frame: its number then its item's name, the
    number alone for a value with no item."""

    def bound(value: int) -> str:
        name = names.get(value)
        return f"{value} {quote_name(name)}" if name is not None else str(value)

    return bound


def _stored_values(frame: CaseFrame, lv_type: LVType | None) -> list[str]:
    """A frame's explicit selector values, one entry for each, in stored order;
    empty when it has none."""
    if (
        lv_type is not None
        and lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING)
        and lv_type.values
        and frame.selector_ranges
    ):
        names = {item.value: name for name, item in lv_type.values.items()}
        bound = _item_bound(names)
        return [_range_text(r, bound) for r in frame.selector_ranges]
    if frame.selector_ranges:
        return [_range_text(r, _number) for r in frame.selector_ranges]
    if not is_string_selector(frame, lv_type):
        return []
    strings = [lvnet_literal_token(s) for s in frame.selector_strings]
    ranges = [
        f"{'' if r.start is None else lvnet_literal_token(r.start)}"
        f"{RANGE_SEPARATOR}"
        f"{'' if r.end is None else lvnet_literal_token(r.end)}"
        for r in frame.selector_string_ranges
    ]
    return [*strings, *ranges]


def case_entries(
    frame: CaseFrame, lv_type: LVType | None, is_error: bool
) -> tuple[str, ...]:
    """The values ``frame`` lists in its header: empty for a default frame that
    matches no value of its own. An error cluster's frame lists ``no-error`` when it
    matches status False, ``error`` when it matches every error, and the codes it
    stores besides."""
    if is_error:
        ranges = error_code_ranges(frame)
        whole = any(r.open_start and r.open_end for r in ranges)
        codes = [
            _range_text(r, _number)
            for r in ranges
            if not (r.open_start and r.open_end)
        ]
        if frame.is_no_error:
            return (NO_ERROR_WORD, *codes)
        if whole:
            return (ERROR_WORD, *codes)
        if codes:
            return tuple(codes)
        return (ERROR_WORD,) if frame.selector_ranges else ()
    values = _stored_values(frame, lv_type)
    if values:
        return tuple(values)
    if frame.boolean_value is not None:
        return (str(frame.boolean_value),)
    if frame.is_default:
        return ()
    return (lvnet_literal_token(str(frame.selector_value)),)


def case_value_text(entries: tuple[str, ...]) -> str:
    """The entries as one text: a frame's stored selector (``NetlistFrame.value``)."""
    return ENTRY_SEPARATOR.join(entries)


def case_header(entries: tuple[str, ...], is_default: bool) -> str:
    """The text between ``case `` and ``:``: the entries, then ``default`` for the
    default frame."""
    listed = (*entries, _LVNET_DEFAULT_KEYWORD) if is_default else entries
    return ENTRY_SEPARATOR.join(listed)


def case_line(header: str) -> str:
    """A ``case`` frame's header line: ``case <header>:`` (``case:`` when
    ``header`` is empty)."""
    head = f"{CASE_FRAME_WORD} {header}" if header else CASE_FRAME_WORD
    return f"{head}{_LVNET_BLOCK_OPEN}"


def read_case_header(header: str) -> tuple[tuple[str, ...], bool]:
    """``(entries, is_default)`` of the text ``case_header`` writes."""
    parts = split_top_level(header, ENTRY_SEPARATOR)
    is_default = bool(parts) and parts[-1] == _LVNET_DEFAULT_KEYWORD
    return tuple(parts[:-1] if is_default else parts), is_default
