"""The subdiagram lines of Sequence and Disable structures (spec §8.2).

``frame <i>:`` is a Flat or Stacked Sequence frame. A Disable structure's
subdiagram is ``subdiagram enabled:`` / ``subdiagram disabled:`` (Diagram
Disable), ``subdiagram "<condition>":`` / ``subdiagram default:`` (Conditional
Disable) or ``subdiagram <i>:`` (Type Specialization); the one that runs of the
last two kinds adds ``(active=True)``. One writer and one reader for the head and
the frame fields it stands for.
"""

from __future__ import annotations

from ..models import DisableStructureKind
from .lvnet_grammar import _LVNET_DEFAULT_KEYWORD
from .lvnet_quoted import LvnetParseError, scan_quoted_literal, unescape_lvnet_string
from .lvnet_scalar import lvnet_literal_token
from .lvnet_settings import lvnet_settings_group, read_trailing_settings
from .netlist_models import NetlistFrame, SubdiagramSettings

FRAME_WORD = "frame"
SUBDIAGRAM_WORD = "subdiagram"
ENABLED_WORD = "enabled"
DISABLED_WORD = "disabled"


def subdiagram_header(
    kind: DisableStructureKind, frame: NetlistFrame, position: int
) -> str:
    """The text of a Disable structure's subdiagram line before its ``:``, for the
    frame at ``position``: ``subdiagram enabled``, ``subdiagram "A==1" with
    (active=True)``, ``subdiagram 2``."""
    if kind is DisableStructureKind.DIAGRAM:
        head = ENABLED_WORD if frame.active else DISABLED_WORD
        return f"{SUBDIAGRAM_WORD} {head}"
    if kind is DisableStructureKind.CONDITIONAL:
        head = (
            _LVNET_DEFAULT_KEYWORD
            if frame.is_default
            else lvnet_literal_token(frame.condition or "")
        )
    else:
        head = str(position)
    settings = lvnet_settings_group(SubdiagramSettings(active=frame.active))
    return f"{SUBDIAGRAM_WORD} {head}{settings}"


def read_subdiagram_header(header: str, where: str) -> tuple[str, bool | None]:
    """A subdiagram line's header (the text after ``subdiagram``) as ``(head, active
    setting)``; the setting is ``None`` when the line has no settings."""
    head, settings = read_trailing_settings(SubdiagramSettings, header, where)
    return head, (settings.active if settings is not None else None)


def disable_frame_fields(
    kind: DisableStructureKind,
    head: str,
    active_setting: bool | None,
    where: str,
) -> tuple[str | None, bool, bool]:
    """``(condition, is_default, active)`` of the subdiagram whose line says ``head``
    and ``active_setting``: the condition of a Conditional Disable's frame, ``None``
    for every other."""
    if kind is DisableStructureKind.DIAGRAM:
        if head not in (ENABLED_WORD, DISABLED_WORD) or active_setting is not None:
            raise LvnetParseError(
                f"{where}: a Diagram Disable subdiagram is 'subdiagram "
                f"{ENABLED_WORD}:' or 'subdiagram {DISABLED_WORD}:', got "
                f"{head!r}"
            )
        return None, False, head == ENABLED_WORD
    active = bool(active_setting)
    if kind is DisableStructureKind.CONDITIONAL:
        if head == _LVNET_DEFAULT_KEYWORD:
            return None, True, active
        if head.startswith('"') and scan_quoted_literal(head, 0) == len(head):
            return unescape_lvnet_string(head), False, active
        raise LvnetParseError(
            f"{where}: a Conditional Disable subdiagram is 'subdiagram "
            f"\"<condition>\":' or 'subdiagram {_LVNET_DEFAULT_KEYWORD}:', got "
            f"{head!r}"
        )
    if not (head.isascii() and head.isdigit()):
        raise LvnetParseError(
            f"{where}: a Type Specialization subdiagram is 'subdiagram <index>:', "
            f"got {head!r}"
        )
    return None, False, active
