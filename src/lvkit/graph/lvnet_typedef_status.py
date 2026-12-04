"""The words of a control's ``status`` (spec §2.1): NI's "Type Def. Status"."""

from __future__ import annotations

from .lvnet_quoted import LvnetParseError
from .models import TypedefStatus

STATUS_KEY = "status"
STRICT_WORD = "strict-type-def"
_WORD_OF_STATUS = {
    TypedefStatus.NOT_A_TYPEDEF: "control",
    TypedefStatus.TYPEDEF: "type-def",
    TypedefStatus.STRICT_TYPEDEF: STRICT_WORD,
}
_STATUS_OF_WORD = {word: status for status, word in _WORD_OF_STATUS.items()}


def status_word(status: TypedefStatus) -> str:
    """``control``, ``type-def`` or ``strict-type-def``."""
    return _WORD_OF_STATUS[status]


def read_status(word: str) -> TypedefStatus:
    """The status ``word`` names; ``LvnetParseError`` for any other word."""
    try:
        return _STATUS_OF_WORD[word]
    except KeyError:
        raise LvnetParseError(
            f"not a control status: {word!r} (expected one of "
            f"{', '.join(_STATUS_OF_WORD)})"
        ) from None
