"""Whether a label is shown: the one read of its ``objFlags`` bit 0x8.

LabVIEW stores a label (a node's, a constant's, a control's) with its own
``objFlags``; bit 0x8 set means the label is hidden. The layout, which records the
labels the renderer leaves out, and the parser, which tells a constant's shown
label from its hidden one, both read the bit here.
"""

from __future__ import annotations

_LABEL_HIDDEN_FLAG = 0x8


def label_is_hidden(objflags_text: str | None) -> bool:
    """Whether a label whose ``<objFlags>`` text is ``objflags_text`` is hidden. A
    label that stores no flags is shown; text that is not a number is read as
    stored no flags."""
    try:
        flags = int((objflags_text or "0").strip())
    except ValueError:
        return False
    return bool(flags & _LABEL_HIDDEN_FLAG)
