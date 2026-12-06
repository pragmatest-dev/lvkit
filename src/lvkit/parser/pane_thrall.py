"""A connector-pane slot's ``ThrallSources``: the slots whose type it follows.

A ``Function`` type descriptor lists its connector-pane slots as ``TypeDesc``
children, in slot order. A slot may carry a ``ThrallSources`` element: slot
numbers of the same pane, separated by white space. The stored number is that
slot's index (in the sample cache the output class slot 3 names slot 11, the
input class slot, in 1101 of 1101 lists of 300 files, whatever the VI's type
numbers are). See ``labview-binary-format.md``, "A connector-pane slot's
ThrallSources".
"""

from __future__ import annotations

import xml.etree.ElementTree as ET


def thrall_sources(slot: ET.Element) -> tuple[int, ...]:
    """The slot numbers a pane slot's ``ThrallSources`` lists, in file order;
    ``()`` for none or when any entry is not a number."""
    text = slot.findtext("ThrallSources")
    if text is None:
        return ()
    try:
        return tuple(int(token) for token in text.split())
    except ValueError:
        return ()
