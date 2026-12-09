"""The values of a case frame as the lvnet text states them (spec §8.2): the header
``case 3 'Tool', default:`` lists the stored selector values and ranges, comma
separated, with the keyword ``default`` last on the Default case.

``case_entries`` states each value the way the file stores it: a number, a range
``a..b`` (open ``..b`` / ``a..``), an enum or ring value by its number then its
item's name (``3 'Tool'``), a string and a string range quoted (``"a".."c"``), a
Boolean, and for an error cluster ``no-error`` / ``error`` and the listed codes.
``case_header`` and ``read_case_header`` write and read the line's text between
``case `` and ``:``; an entry is one text for each value, and ``read_case_entries``
reads the entries back into the frame's matches.
"""

from __future__ import annotations

from collections.abc import Callable

from ..models import LVType, LVTypeKind, ScalarValue
from ..string_literal import quote_name
from .border_kind import BorderKind
from .lvnet_grammar import _LVNET_BLOCK_OPEN, _LVNET_DEFAULT_KEYWORD
from .lvnet_lex import read_name, split_top_level
from .lvnet_quoted import LvnetParseError, scan_quoted_literal, unescape_lvnet_string
from .lvnet_scalar import lvnet_literal_token
from .netlist_models import CaseMatch, ErrorCase, NetlistFrame, NetlistScope
from .selector_text import RANGE_SEPARATOR

NO_ERROR_WORD = "no-error"
ERROR_WORD = "error"
ENTRY_SEPARATOR = ", "
CASE_FRAME_WORD = "case"
_Bound = Callable[[int], str]


_ERROR_WORD_OF = {ErrorCase.NO_ERROR: NO_ERROR_WORD, ErrorCase.ERROR: ERROR_WORD}
_ERROR_CASE_OF_WORD = {word: case for case, word in _ERROR_WORD_OF.items()}


def _bound_of(selector: LVType | None) -> _Bound:
    """How a number of a frame's matches is stated: an enum or ring value by its
    number then its item's name (``3 'Tool'``, the number alone for a value with no
    item), any other number as it is."""
    if (
        selector is not None
        and selector.kind in (LVTypeKind.ENUM, LVTypeKind.RING)
        and selector.values
    ):
        names = {item.value: name for name, item in selector.values.items()}

        def bound(value: int) -> str:
            name = names.get(value)
            return f"{value} {quote_name(name)}" if name is not None else str(value)

        return bound
    return str


def _value_text(value: ScalarValue, bound: _Bound) -> str:
    """One value of a match: a Boolean as ``True``/``False``, a number through
    ``bound``, a string quoted."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return bound(value)
    return lvnet_literal_token(value)


def _match_text(match: CaseMatch, bound: _Bound) -> str:
    """One match: ``5``, ``7..9``, ``..9``, ``7..``, ``..`` or a string / string
    range (``"a".."c"``)."""
    if not match.is_range:
        return _value_text(match.low, bound)
    low = "" if match.low is None else _value_text(match.low, bound)
    high = "" if match.high is None else _value_text(match.high, bound)
    return f"{low}{RANGE_SEPARATOR}{high}"


def case_entries(frame: NetlistFrame, selector: LVType | None) -> tuple[str, ...]:
    """The values ``frame`` lists in its header, a frame of a selector of type
    ``selector``: empty for a default frame that matches no value of its own. An
    error cluster's frame lists ``no-error`` when it matches status False, ``error``
    when it matches every error, and the codes it stores besides."""
    bound = _bound_of(selector)
    word = () if frame.error_case is None else (_ERROR_WORD_OF[frame.error_case],)
    return (*word, *(_match_text(m, bound) for m in frame.matches))


def _read_value(text: str) -> ScalarValue:
    """The value a bound of an entry says: a quoted string, ``True`` / ``False``, or
    a number (an enum or ring item's name after it is the item's own)."""
    if text.startswith('"'):
        return unescape_lvnet_string(text)
    if text in (str(True), str(False)):
        return text == str(True)
    number, _, _ = text.partition(" ")
    try:
        return int(number)
    except ValueError:
        raise LvnetParseError(f"not a case value: {text!r}") from None


def _scan_bound(text: str, start: int) -> int:
    """The index one past the bound that opens at ``text[start]``: a quoted string,
    or a number with the item's quoted name after it."""
    if text[start : start + 1] == '"':
        return scan_quoted_literal(text, start)
    end = start
    while end < len(text) and not text.startswith(RANGE_SEPARATOR, end):
        if text[end] == "'":
            return read_name(text, end)[1]
        end += 1
    return end


def _read_match(entry: str) -> CaseMatch:
    """The match one entry says (``CaseMatch``: a value, or a range)."""
    end = 0 if entry.startswith(RANGE_SEPARATOR) else _scan_bound(entry, 0)
    low_text, rest = entry[:end], entry[end:]
    low = _read_value(low_text) if low_text else None
    if not rest:
        if low is None:
            raise LvnetParseError(f"empty case value: {entry!r}")
        return CaseMatch(low)
    if not rest.startswith(RANGE_SEPARATOR):
        raise LvnetParseError(f"not a case value: {entry!r}")
    high_text = rest[len(RANGE_SEPARATOR) :]
    high = _read_value(high_text) if high_text else None
    return CaseMatch(low, high, is_range=True)


def read_case_entries(
    entries: tuple[str, ...],
) -> tuple[ErrorCase | None, tuple[CaseMatch, ...]]:
    """``(error_case, matches)`` of the entries ``case_entries`` writes."""
    error_case = None
    if entries and entries[0] in _ERROR_CASE_OF_WORD:
        error_case = _ERROR_CASE_OF_WORD[entries[0]]
        entries = entries[1:]
    return error_case, tuple(_read_match(e) for e in entries)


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


def selector_type(scope: NetlistScope) -> LVType | None:
    """The type the case structure ``scope`` declares for its selector, ``None``
    when it declares none."""
    return next(
        (
            t.declared.lv_type
            for t in scope.terminals
            if t.net.kind is BorderKind.SELECTOR
        ),
        None,
    )
