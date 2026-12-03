"""A front-panel key binding: a keyboard key bound to a Boolean control.

The numbers are those the file stores in the panel's ``keyMappingList``. ``key``
is the ``VKey`` (LabVIEW's own key number); ``action`` is the ``Action``
(0, 1 or 2 in every VI of the sample corpus: which one is the Focus key and
which the Toggle key of the Boolean is not recorded in what the file stores).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class KeyBinding:
    """One key bound to a control, as stored."""

    action: int
    key: int
