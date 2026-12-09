"""The text a frame is shown with in JSON and the diff, made from the frame's data:
its value (the key a drive or a placement names the frame by) and its label (what
LabVIEW titles the frame with)."""

from __future__ import annotations

from ..models import (
    DisableStructureKind,
    LVType,
    LVTypeKind,
    ScalarValue,
    SelectorRange,
)
from ..models import _is_error_cluster as is_error_cluster
from ..parser.nodes.event import event_label_part, frame_label
from .lvnet_case_values import ENTRY_SEPARATOR, case_entries, selector_type
from .netlist_events import RegisteredEventSource
from .netlist_models import (
    CaseMatch,
    ErrorCase,
    NetlistFrame,
    NetlistScope,
    ScopeKind,
)
from .op_walk import _double_quote, _format_ranges, _range_tokens
from .selector_text import StringRangeText, quote_selector_value

_DEFAULT_LABEL = "Default"
DEFAULT_FRAME_KEY = "default"


def frame_value_text(scope: NetlistScope, position: int) -> str:
    """The stored selector of the frame at ``position`` of ``scope``, as text: a case
    frame's entries joined by ``, ``, a Sequence or Event frame's index, a Diagram
    Disable or Type Specialization frame's position, a Conditional Disable frame's
    condition (empty for its default frame), and empty for a loop's or an In Place
    Element's single body."""
    frame = scope.frames[position]
    if scope.kind == ScopeKind.CASE:
        return ENTRY_SEPARATOR.join(case_entries(frame, selector_type(scope)))
    if scope.kind in (ScopeKind.SEQUENCE, ScopeKind.EVENT):
        return str(frame.index)
    if scope.kind == ScopeKind.DISABLED:
        if scope.disable_kind is DisableStructureKind.CONDITIONAL:
            return frame.condition or ""
        return str(position)
    return ""


def frame_key_text(scope: NetlistScope, position: int) -> str:
    """What names the frame at ``position`` of ``scope`` in the text of a merge:
    ``default`` for a default frame, else its value."""
    if scope.frames[position].is_default:
        return DEFAULT_FRAME_KEY
    return frame_value_text(scope, position)


def frame_label_text(scope: NetlistScope, position: int) -> str:
    """The label of the frame at ``position`` of ``scope``: a case frame's selector
    values (an enum item's name, ``No Error``, a quoted string, ``True``) with
    ``Default`` for a default frame, an Event frame's stored label, a Sequence
    frame's index, a Disable frame's ``Enabled`` / ``Disabled`` / ``[<n>]`` /
    condition, and empty for a loop's or an In Place Element's single body."""
    frame = scope.frames[position]
    if scope.kind == ScopeKind.CASE:
        return _case_label(frame, selector_type(scope))
    if scope.kind == ScopeKind.SEQUENCE:
        return str(frame.index)
    if scope.kind == ScopeKind.EVENT:
        return _event_label(frame, position)
    if scope.kind == ScopeKind.DISABLED:
        return _disable_label(scope, position)
    return ""


def _event_label(frame: NetlistFrame, position: int) -> str:
    """An Event Structure frame's label as LabVIEW shows it: the text it stores for
    the frame it last displayed, else ``[<index>]`` and each event's part
    (``"Stop": Value Change``) in the order the file lists them."""
    if frame.displayed_label is not None:
        return frame.displayed_label
    parts = [
        event_label_part(
            event.caption,
            event.type_code,
            event.source.row
            if isinstance(event.source, RegisteredEventSource)
            else None,
        )
        for event in frame.events
    ]
    return frame_label(position, parts)


def _disable_label(scope: NetlistScope, position: int) -> str:
    frame = scope.frames[position]
    if scope.disable_kind is DisableStructureKind.CONDITIONAL:
        return _DEFAULT_LABEL if frame.is_default else (frame.condition or "")
    if scope.disable_kind is DisableStructureKind.TYPE_SPEC:
        return f"[{position}]"
    if frame.active:
        return "Enabled"
    return "Disabled" if len(scope.frames) == 2 else f"Disabled [{position}]"


def _selector_range(match: CaseMatch) -> SelectorRange:
    """``match`` (numbers) as the range the label's tokens are made from."""
    low, high = match.low, match.high
    if not match.is_range:
        assert isinstance(low, int)
        return SelectorRange(start=low, end=low)
    return SelectorRange(
        start=low if isinstance(low, int) else 0,
        end=high if isinstance(high, int) else 0,
        open_start=low is None,
        open_end=high is None,
    )


def _is_whole(match: CaseMatch) -> bool:
    """Whether ``match`` is a range open at both ends."""
    return match.is_range and match.low is None and match.high is None


def _is_int(value: ScalarValue) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _holds_numbers(matches: tuple[CaseMatch, ...], selector: LVType | None) -> bool:
    """Whether ``matches`` are numbers: one has a number at an end, or every one is
    a range open at both ends and the selector is not a string."""
    if any(_is_int(m.low) or _is_int(m.high) for m in matches):
        return True
    is_string = selector is not None and selector.underlying_type == "String"
    return bool(matches) and all(_is_whole(m) for m in matches) and not is_string


def _is_text(match: CaseMatch) -> bool:
    return isinstance(match.low, str) or isinstance(match.high, str)


def _item_names(selector: LVType | None) -> dict[int, str] | None:
    if (
        selector is not None
        and selector.kind in (LVTypeKind.ENUM, LVTypeKind.RING)
        and selector.values
    ):
        return {item.value: name for name, item in selector.values.items()}
    return None


def _error_values(frame: NetlistFrame) -> tuple[str, ...]:
    """The parts of an error cluster frame's label."""
    ranges = [_selector_range(m) for m in frame.matches]
    if frame.all_codes:
        ranges.append(SelectorRange(start=0, end=0, open_start=True, open_end=True))
    listed = [f"Error {_format_ranges(ranges, str)}"] if ranges else []
    if frame.error_case is ErrorCase.NO_ERROR:
        return ("No Error", *listed)
    if listed:
        return tuple(listed)
    return ("Error",) if frame.error_case is ErrorCase.ERROR else ()


def _values(
    frame: NetlistFrame, selector: LVType | None, is_error: bool
) -> tuple[str, ...]:
    """The values the label of ``frame`` lists, unquoted and in order."""
    if is_error:
        return _error_values(frame)
    matches = frame.matches
    if _holds_numbers(matches, selector):
        names = _item_names(selector)
        fmt = str if names is None else (lambda i: names.get(i, str(i)))
        return tuple(_range_tokens([_selector_range(m) for m in matches], fmt))
    return tuple(
        StringRangeText(m.low, m.high)  # type: ignore[arg-type]
        if m.is_range
        else str(m.low)
        for m in matches
    )


def _case_label(frame: NetlistFrame, selector: LVType | None) -> str:
    is_error = selector is not None and is_error_cluster(selector)
    values = _values(frame, selector, is_error)
    described = bool(values) and (
        is_error or any(isinstance(m.low, bool) for m in frame.matches)
    )
    shown = (*values, _DEFAULT_LABEL) if frame.is_default and not described else values
    is_text = any(_is_text(m) for m in frame.matches) or bool(
        selector is not None and selector.underlying_type == "String"
    )
    if not is_text:
        return ", ".join(shown)
    own = len(values)
    quoted = (quote_selector_value(v, _double_quote) for v in shown[:own])
    return ", ".join([*quoted, *shown[own:]])
