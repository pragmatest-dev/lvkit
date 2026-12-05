"""The target a node line names after its handle (spec §7, the ``<what>`` column):
the control a ``local-variable`` or ``vi-server-reference`` taps, the control of a
Global VI a ``global-variable`` taps, and the variable of a library a
``shared-variable`` reads or writes.

One writer and one reader for each; the reader is the exact inverse of the writer.
A control is ``front-panel::'<label>'[#<uid>]`` (``lvnet_handles``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ..string_literal import quote_name
from .lvnet_grammar import _LVNET_REFERENCE_TARGET_WORDS, _LVNET_TERMINAL_SEP
from .lvnet_handles import (
    control_reference_text,
    read_control_reference,
)
from .lvnet_lex import read_name
from .lvnet_quoted import LvnetParseError, scan_quoted_literal, unescape_lvnet_string
from .lvnet_value_write import undecoded_text
from .netlist_models import ControlRef, ReferenceTarget, ReferenceTargetKind

ControlText = Callable[[str, str | None], str]


def label_only_control_text(name: str, uid: str | None) -> str:
    """``front-panel::'<label>'`` with no ``#<uid>``."""
    return control_reference_text(name, None)


_UNKNOWN = "?"
_REASON_OPEN = f"{_UNKNOWN}(reason="


def control_target_text(target: ReferenceTarget, control_text: ControlText) -> str:
    """``this-vi``, ``this-application``, ``?`` or ``front-panel::'<label>'``, with
    ``#<uid>`` after the label when another control or indicator has it too
    (``control_text`` spells the control)."""
    word = _LVNET_REFERENCE_TARGET_WORDS.get(target.kind)
    if word is not None:
        return word
    if target.kind is ReferenceTargetKind.STATIC_VI:
        assert target.vi is not None
        return quote_name(target.vi)
    control = target.control
    assert control is not None
    return control_text(control.name, control.front_panel_uid)


def read_control_target(text: str, where: str) -> ReferenceTarget:
    """The target ``control_target_text`` wrote."""
    for kind, word in _LVNET_REFERENCE_TARGET_WORDS.items():
        if text == word:
            return ReferenceTarget(kind)
    if text.startswith("'"):
        try:
            vi, end = read_name(text)
        except LvnetParseError as error:
            raise LvnetParseError(f"{where}: {error}") from error
        if end != len(text):
            raise LvnetParseError(f"{where}: text after the VI name: {text!r}")
        return ReferenceTarget(ReferenceTargetKind.STATIC_VI, vi=vi)
    try:
        found = read_control_reference(text)
    except LvnetParseError as error:
        raise LvnetParseError(f"{where}: {error}") from error
    if found is None or found[1] != len(text):
        raise LvnetParseError(
            f"{where}: a target is this-vi, this-application, ?, "
            f"front-panel::'<label>' or '<VI identity>': {text!r}"
        )
    reference = found[0]
    return ReferenceTarget(
        ReferenceTargetKind.CONTROL,
        ControlRef(
            name=reference.name, terminal_uid=None, front_panel_uid=reference.uid
        ),
    )


def global_target_text(global_vi: str, control: str) -> str:
    """``'<Global VI>'::front-panel::'<label>'``."""
    return (
        f"{quote_name(global_vi)}{_LVNET_TERMINAL_SEP}"
        f"{control_reference_text(control, None)}"
    )


def read_global_target(text: str, where: str) -> tuple[str, str]:
    """``(Global VI, control label)`` of the target ``global_target_text`` wrote."""
    try:
        global_vi, end = read_name(text)
        if text[end : end + len(_LVNET_TERMINAL_SEP)] != _LVNET_TERMINAL_SEP:
            raise LvnetParseError(f"expected '{_LVNET_TERMINAL_SEP}' after the VI")
        found = read_control_reference(text, end + len(_LVNET_TERMINAL_SEP))
    except LvnetParseError as error:
        raise LvnetParseError(f"{where}: {error}") from error
    if found is None or found[1] != len(text):
        raise LvnetParseError(
            f"{where}: a global variable's target is "
            f"'<Global VI>'::front-panel::'<label>': {text!r}"
        )
    return global_vi, found[0].name


@dataclass(frozen=True)
class SharedVariableTarget:
    """A ``shared-variable``'s target, split: the library (``None`` when the node's
    library is not recorded), why its link could not be read (``None`` when it was)
    and the variable's name."""

    library: str | None
    library_unreadable: str | None
    variable: str


def shared_target_text(
    library: str | None, library_unreadable: str | None, variable: str
) -> str:
    """``'<library>'::'<variable>'``; the library is ``?`` when the node records
    none and ``?(reason="…")`` when its link record could not be read."""
    if library is not None:
        head = quote_name(library)
    elif library_unreadable is not None:
        head = undecoded_text(library_unreadable)
    else:
        head = _UNKNOWN
    return f"{head}{_LVNET_TERMINAL_SEP}{quote_name(variable)}"


def read_shared_target(text: str, where: str) -> SharedVariableTarget:
    """The target ``shared_target_text`` wrote."""
    library: str | None = None
    unreadable: str | None = None
    try:
        if text.startswith(_REASON_OPEN):
            start = len(_REASON_OPEN)
            end = scan_quoted_literal(text, start)
            unreadable = unescape_lvnet_string(text[start:end])
            if text[end : end + 1] != ")":
                raise LvnetParseError("expected ')' after the reason")
            end += 1
        elif text.startswith(_UNKNOWN):
            end = len(_UNKNOWN)
        else:
            library, end = read_name(text)
        if text[end : end + len(_LVNET_TERMINAL_SEP)] != _LVNET_TERMINAL_SEP:
            raise LvnetParseError(f"expected '{_LVNET_TERMINAL_SEP}' after the library")
        variable, last = read_name(text, end + len(_LVNET_TERMINAL_SEP))
    except LvnetParseError as error:
        raise LvnetParseError(f"{where}: {error}") from error
    if last != len(text):
        raise LvnetParseError(
            f"{where}: a shared variable's target is '<library>'::'<variable>': "
            f"{text!r}"
        )
    return SharedVariableTarget(library, unreadable, variable)
