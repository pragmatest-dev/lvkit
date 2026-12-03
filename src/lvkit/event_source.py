"""Where an Event Structure event comes from (an ``EventSpec``'s ``source``)
and the Edit Events options its ``regFlags`` word stores.

The values are the ones the file stores. ``source`` takes exactly the four
values below in every block diagram of the sample corpus; any other stored
value is kept raw by the reader (``FrameEvent.source_code``) and has no
``EventSourceKind`` member.
"""

from __future__ import annotations

from enum import IntEnum

# ``regFlags`` is stored as a signed 32-bit number; the bits are read from its
# unsigned form.
REG_FLAGS_MASK = 0xFFFFFFFF

# Edit Events: "Lock panel (defer processing of user actions) until the event
# case completes".
REG_FLAG_LOCK_PANEL = 0x1


class EventSourceKind(IntEnum):
    """An ``EventSpec``'s ``source``."""

    # A registered (dynamic) event: ``dynIndex`` names its registration row.
    REGISTERED = 1
    # A front-panel object: ``ddoUID`` names the control.
    FRONT_PANEL = 3
    # The application.
    APPLICATION = 4
    # This VI.
    THIS_VI = 5


def event_source_kind(code: int | None) -> EventSourceKind | None:
    """The member for a stored ``source`` value; None when it is absent or is
    not one of the four values above."""
    if code is None:
        return None
    try:
        return EventSourceKind(code)
    except ValueError:
        return None
