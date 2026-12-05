"""A node's handle (spec §9): the one name a node has where it is declared and
wherever a wire reads it.

A node that runs one named thing, a ``subvi``, a ``function``, a ``border-node`` or an
``invoke-node`` (by its method), is ``'<name>'#<uid>``: that name, quoted, and the
node's block-diagram uid. The
reference to one of its terminals is ``<handle>::<terminal>``. A Feedback Node is
``feedback-node#<uid>``. A variable, a VI Server reference and a formula are
``<kind>#<uid>``, the kind's keyword and the uid. A structure is ``<word>#<uid>``
(``case-structure#7``). A constant with a line of its own is ``constant#<uid>``. A
control or indicator of the VI's own front panel is ``front-panel::'<label>'``, with
``#<uid>`` when the label is shared.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..string_literal import quote_name
from .lvnet_grammar import _LVNET_FRONT_PANEL_WORD, _STRUCTURE_WORDS_PATTERN
from .lvnet_lex import read_name, scan_name_handle, scan_uid
from .lvnet_quoted import LvnetParseError
from .netlist_models import NetlistInstanceKind

_UID_MARK = "#"
# The name of a node whose name lvkit does not know: written ``?`` (§2.3).
UNMAPPED_NAME = "?"
_TERMINAL_SEP = "::"

# The kinds whose handle is ``'<name>'#<uid>``; an Invoke Node with no stored method
# has no name to write, and its handle is ``invoke-node#<uid>`` (it is in both sets).
_NAME_HANDLE_KINDS = frozenset(
    {
        NetlistInstanceKind.SUBVI,
        NetlistInstanceKind.EXPRESS_VI,
        NetlistInstanceKind.FUNCTION,
        NetlistInstanceKind.BORDER_NODE,
        NetlistInstanceKind.CALL_LIBRARY,
        NetlistInstanceKind.INVOKE_NODE,
    }
)


# The kinds whose handle is ``<kind>#<uid>``.
_KIND_HANDLE_KINDS = frozenset(
    {
        NetlistInstanceKind.LOCAL_VARIABLE,
        NetlistInstanceKind.GLOBAL_VARIABLE,
        NetlistInstanceKind.SHARED_VARIABLE,
        NetlistInstanceKind.VI_SERVER_REFERENCE,
        NetlistInstanceKind.PROPERTY_NODE,
        NetlistInstanceKind.INVOKE_NODE,
        NetlistInstanceKind.EVENT_DATA_NODE,
        NetlistInstanceKind.EVENT_FILTER_NODE,
        NetlistInstanceKind.FORMULA_NODE,
        NetlistInstanceKind.EXPRESSION_NODE,
        NetlistInstanceKind.FREE_LABEL,
    }
)


def has_kind_handle(kind: NetlistInstanceKind) -> bool:
    """Whether ``kind``'s handle is ``<kind>#<uid>``."""
    return kind in _KIND_HANDLE_KINDS


def kind_handle_text(keyword: str, uid: str) -> str:
    """``<kind>#<uid>``: ``keyword`` is the kind's header word."""
    return f"{keyword}{_UID_MARK}{uid}"


def opens_kind_handle(keyword: str, text: str) -> bool:
    """Whether ``text`` begins ``<keyword>#``, as the line of a node whose handle
    is ``<kind>#<uid>`` does."""
    return text.startswith(f"{keyword}{_UID_MARK}")


def read_kind_handle(keyword: str, text: str) -> str | None:
    """The uid of the ``<keyword>#<uid>`` that is the whole of ``text``, or ``None``
    when ``text`` is not one."""
    prefix = f"{keyword}{_UID_MARK}"
    if not text.startswith(prefix):
        return None
    uid = text[len(prefix) :]
    return uid if uid.isascii() and uid.isdigit() else None


def has_name_handle(kind: NetlistInstanceKind) -> bool:
    """Whether ``kind``'s handle is ``'<name>'#<uid>``."""
    return kind in _NAME_HANDLE_KINDS


def name_handle_text(name: str, uid: str) -> str:
    """``'<name>'#<uid>``."""
    return f"{quote_name(name)}{_UID_MARK}{uid}"


def unmapped_name_handle_text(uid: str) -> str:
    """``?#<uid>``: the handle of a node whose name lvkit does not know (§7)."""
    return f"{UNMAPPED_NAME}{_UID_MARK}{uid}"


@dataclass(frozen=True)
class NameHandle:
    """A read ``'<name>'#<uid>``, or ``?#<uid>`` (name ``?``)."""

    name: str
    uid: str


def read_name_handle(text: str, start: int = 0) -> tuple[NameHandle, int] | None:
    """``(the handle, the index after it)`` of the ``'<name>'#<uid>`` at
    ``text[start]``, or ``None`` when the text there is not one (it does not open
    with a quote, the quote never closes, or no ``#<digits>`` follows it)."""
    if text.startswith(f"{UNMAPPED_NAME}{_UID_MARK}", start):
        end = scan_uid(text, start + len(UNMAPPED_NAME))
        if end is None:
            return None
        return NameHandle(UNMAPPED_NAME, text[start + 2 : end]), end
    end = scan_name_handle(text, start)
    if end is None:
        return None
    name, name_end = read_name(text, start)
    return NameHandle(name, text[name_end + len(_UID_MARK) : end]), end


def require_name_handle(text: str, where: str) -> NameHandle:
    """The whole of ``text`` as a ``'<name>'#<uid>`` or ``?#<uid>``; anything else is
    a grammar violation."""
    found = read_name_handle(text)
    if found is None or found[1] != len(text):
        raise LvnetParseError(
            f"{where}: expected a handle written '<name>'#<uid>, got {text!r}"
        )
    return found[0]


_FEEDBACK_WORD = "feedback-node"
_FEEDBACK_PREFIX = f"{_FEEDBACK_WORD}{_UID_MARK}"
_FEEDBACK_VALUE = "value"


def feedback_handle_text(uid: str) -> str:
    """``feedback-node#<uid>``: the handle of a Feedback Node (spec §7, §9)."""
    return f"{_FEEDBACK_PREFIX}{uid}"


def feedback_reference_text(uid: str) -> str:
    """``feedback-node#<uid>::value``: what a wire from a Feedback Node reads."""
    return f"{feedback_handle_text(uid)}{_TERMINAL_SEP}{_FEEDBACK_VALUE}"


def opens_feedback_line(text: str) -> bool:
    """Whether ``text`` begins with ``feedback-node#``, as a Feedback Node's line
    does."""
    return text.startswith(_FEEDBACK_PREFIX)


def read_feedback_reference(text: str) -> str | None:
    """The uid of the ``feedback-node#<uid>::value`` that is the whole of ``text``,
    or ``None`` when ``text`` is not one."""
    handle, sep, terminal = text.partition(_TERMINAL_SEP)
    if not sep or terminal != _FEEDBACK_VALUE:
        return None
    return read_feedback_handle(handle)


def read_feedback_handle(text: str) -> str | None:
    """The uid of the ``feedback-node#<uid>`` that is the whole of ``text``, or
    ``None`` when ``text`` is not one."""
    if not text.startswith(_FEEDBACK_PREFIX):
        return None
    uid = text[len(_FEEDBACK_PREFIX) :]
    return uid if uid.isascii() and uid.isdigit() else None


_STRUCTURE_HANDLE_RE = re.compile(rf"^(?:{_STRUCTURE_WORDS_PATTERN})#(?P<uid>\d+)$")


def read_structure_handle(text: str) -> str | None:
    """The uid of the structure handle ``<word>#<uid>`` that is the whole of
    ``text``, or ``None`` when ``text`` is not one."""
    found = _STRUCTURE_HANDLE_RE.match(text)
    return found["uid"] if found is not None else None


_CONSTANT_WORD = "constant"
_CONSTANT_PREFIX = f"{_CONSTANT_WORD}{_UID_MARK}"
_CONSTANT_VALUE = "value"


def constant_handle_text(uid: str) -> str:
    """``constant#<uid>``: the handle of a constant that has a line of its own (spec
    §10.1), the same text that line begins with."""
    return f"{_CONSTANT_PREFIX}{uid}"


def constant_reference_text(uid: str) -> str:
    """``constant#<uid>::value``: what a wire from that constant's line reads."""
    return f"{constant_handle_text(uid)}{_TERMINAL_SEP}{_CONSTANT_VALUE}"


def opens_constant_line(text: str) -> bool:
    """Whether ``text`` begins with ``constant#``, as a constant's line does."""
    return text.startswith(_CONSTANT_PREFIX)


def read_constant_handle(text: str) -> str | None:
    """The uid of the ``constant#<uid>`` that is the whole of ``text``, or ``None``
    when ``text`` is not one."""
    if not text.startswith(_CONSTANT_PREFIX):
        return None
    uid = text[len(_CONSTANT_PREFIX) :]
    return uid if uid.isascii() and uid.isdigit() else None


def read_constant_reference(text: str) -> str | None:
    """The uid of the ``constant#<uid>::value`` that is the whole of ``text``, or
    ``None`` when ``text`` is not one."""
    handle, sep, terminal = text.partition(_TERMINAL_SEP)
    if not sep or terminal != _CONSTANT_VALUE:
        return None
    return read_constant_handle(handle)


def split_reference(text: str) -> tuple[str, str] | None:
    """``(handle, terminal text)`` of ``<handle>::<terminal>``, or ``None`` when
    ``text`` is not a terminal reference. A ``'<name>'#<uid>`` handle ends at its
    uid, so a ``::`` inside its name does not split it."""
    found = read_name_handle(text)
    if found is not None:
        end = found[1]
        if text[end : end + len(_TERMINAL_SEP)] != _TERMINAL_SEP:
            return None
        return text[:end], text[end + len(_TERMINAL_SEP) :]
    handle, sep, terminal = text.partition(_TERMINAL_SEP)
    return (handle, terminal) if sep else None


_CONTROL_PREFIX = f"{_LVNET_FRONT_PANEL_WORD}{_TERMINAL_SEP}"


def control_reference_text(name: str, uid: str | None) -> str:
    """``front-panel::'<label>'``, with ``#<uid>`` after the label when another
    control or indicator has it too (spec §9)."""
    text = f"{_CONTROL_PREFIX}{quote_name(name)}"
    return text if uid is None else f"{text}{_UID_MARK}{uid}"


@dataclass(frozen=True)
class ControlReference:
    """A read ``front-panel::'<label>'[#<uid>]``."""

    name: str
    uid: str | None


def read_control_reference(
    text: str, start: int = 0
) -> tuple[ControlReference, int] | None:
    """``(the reference, the index after it)`` of the control reference at
    ``text[start]``, or ``None`` when the text there does not open with
    ``front-panel::``. A reference that opens that way and is malformed is a grammar
    violation."""
    if not text.startswith(_CONTROL_PREFIX, start):
        return None
    at = start + len(_CONTROL_PREFIX)
    name, end = read_name(text, at)
    uid: str | None = None
    if text[end : end + len(_UID_MARK)] == _UID_MARK:
        uid_end = scan_uid(text, end)
        if uid_end is None:
            raise LvnetParseError(f"a control's #<uid> is digits: {text[start:]!r}")
        uid = text[end + len(_UID_MARK) : uid_end]
        end = uid_end
    return ControlReference(name, uid), end
