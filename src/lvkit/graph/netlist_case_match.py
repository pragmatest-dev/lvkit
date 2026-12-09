"""What a case frame matches, from the graph's ``CaseFrame``: the data
``NetlistFrame`` holds (``matches``, ``error_case``, ``all_codes``). Every view writes
its text from it."""

from __future__ import annotations

from ..models import CaseFrame, LVType, SelectorRange
from .netlist_models import CaseMatch, ErrorCase
from .op_walk import error_code_ranges, is_string_selector


def _range_match(selector: SelectorRange) -> CaseMatch:
    """One stored range as a match: a single value, or a range with ``None`` for an
    open end."""
    if selector.is_single:
        return CaseMatch(selector.start)
    return CaseMatch(
        None if selector.open_start else selector.start,
        None if selector.open_end else selector.end,
        is_range=True,
    )


def _is_whole(selector: SelectorRange) -> bool:
    return selector.open_start and selector.open_end


def case_frame_matches(
    frame: CaseFrame, lv_type: LVType | None, is_error: bool
) -> tuple[ErrorCase | None, bool, tuple[CaseMatch, ...]]:
    """``(error_case, all_codes, matches)`` of ``frame``, a frame of a selector of
    type ``lv_type`` (``is_error``: an error cluster). An error cluster's frame
    matches its status by ``error_case``, every code by ``all_codes`` and the codes
    it lists in ``matches``; any other frame lists its values and ranges in
    ``matches``, none for a default frame that matches no value of its own."""
    if is_error:
        ranges = error_code_ranges(frame)
        all_codes = any(_is_whole(r) for r in ranges)
        codes = tuple(_range_match(r) for r in ranges if not _is_whole(r))
        if frame.is_no_error:
            return ErrorCase.NO_ERROR, all_codes, codes
        if all_codes:
            return ErrorCase.ERROR, True, codes
        if codes:
            return None, False, codes
        return (ErrorCase.ERROR if frame.selector_ranges else None), False, ()
    if frame.selector_ranges:
        return None, False, tuple(_range_match(r) for r in frame.selector_ranges)
    if is_string_selector(frame, lv_type):
        strings = tuple(CaseMatch(s) for s in frame.selector_strings)
        ranges = tuple(
            CaseMatch(r.start, r.end, is_range=True)
            for r in frame.selector_string_ranges
        )
        if strings or ranges:
            return None, False, (*strings, *ranges)
    if frame.boolean_value is not None:
        return None, False, (CaseMatch(frame.boolean_value),)
    if frame.is_default:
        return None, False, ()
    return None, False, (CaseMatch(str(frame.selector_value)),)
