"""The events one Event Structure frame handles, as the lvnet text states them
(spec §8.2): where the event comes from, which event it is and the two Edit Events
options the file stores for it.

``NetlistEvent`` holds what ``<event source> '<event name>'`` and its settings say,
built from the graph's ``FrameEvent`` (``netlist_event``) and read back from the
text (``lvnet_reconstruct_events``). A control is named by its label and its terminal on
the block diagram, the way every other reference to a control is
(``ControlRef``); a front-panel object that is no control of the VI (a pane) is
named by its uid.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Annotated, ClassVar

from pydantic import Discriminator, Tag

from ..event_source import EventSourceKind
from ..models import FPTerminal, FrameEvent, Terminal
from .json_record import JsonRecord, kind_of

THIS_APPLICATION_WORD = "this-application"
THIS_VI_WORD = "this-vi"
PANE_WORD = "pane"


@dataclass(frozen=True)
class FrontPanelEventSource(JsonRecord):
    """A control of the VI's front panel: its label, the uid of its terminal on the
    block diagram and its object uid on the front panel."""

    json_kind: ClassVar[str | None] = "control"

    name: str
    terminal_uid: str | None
    front_panel_uid: str | None = None


@dataclass(frozen=True)
class PaneEventSource(JsonRecord):
    """A front-panel object that is no control of the VI (the pane): its uid."""

    json_kind: ClassVar[str | None] = PANE_WORD

    uid: str


@dataclass(frozen=True)
class ApplicationEventSource(JsonRecord):
    """The application (the Timeout event, Application Instance Close)."""

    json_kind: ClassVar[str | None] = THIS_APPLICATION_WORD


@dataclass(frozen=True)
class ThisVIEventSource(JsonRecord):
    """This VI."""

    json_kind: ClassVar[str | None] = THIS_VI_WORD


@dataclass(frozen=True)
class RegisteredEventSource(JsonRecord):
    """A registered event: ``dyn_index`` is the row of the registration the
    structure's dynamic terminal carries (1-based; ``None`` when the file stores
    none) and ``row`` that row's name, when the registration names it."""

    json_kind: ClassVar[str | None] = "registered"

    row: str | None
    dyn_index: int | None


@dataclass(frozen=True)
class UnstoredEventSource(JsonRecord):
    """An event whose stored source is none of the four lvkit names, or that has
    none; ``code`` is the stored value."""

    json_kind: ClassVar[str | None] = "unstored"

    code: int | None


EventSource = Annotated[
    Annotated[FrontPanelEventSource, Tag("control")]
    | Annotated[PaneEventSource, Tag(PANE_WORD)]
    | Annotated[ApplicationEventSource, Tag(THIS_APPLICATION_WORD)]
    | Annotated[ThisVIEventSource, Tag(THIS_VI_WORD)]
    | Annotated[RegisteredEventSource, Tag("registered")]
    | Annotated[UnstoredEventSource, Tag("unstored")],
    Discriminator(kind_of),
]


@dataclass(frozen=True)
class NetlistEvent(JsonRecord):
    """One event of a frame: ``type_code`` is its stored event type (``None`` when
    the file stores none), ``lock_front_panel`` Edit Events' "Lock front panel
    until the event case for this event completes" (bit 0x1 of ``regFlags``, on
    unless the file stores it clear) and ``reg_flags_other`` the other bits of
    ``regFlags``, which lvkit does not decode (0 when none is set). ``caption`` is
    the caption the front panel shows for the control the event comes from (the
    text of an lvnet event states the control's label and its terminal, not the
    caption); ``None`` when the event has no control or the file gives none."""

    source: EventSource
    type_code: int | None
    lock_front_panel: bool = True
    reg_flags_other: int = 0
    caption: str | None = field(default=None, compare=False)


def netlist_event(
    event: FrameEvent, controls: Sequence[Terminal], uid_of: Callable[[str], str]
) -> NetlistEvent:
    """The event ``event`` (a frame's ``FrameEvent``) as the text states it.
    ``controls`` are the VI's front-panel terminals (the control an event names
    is the one whose id is ``event.source_terminal_id``); ``uid_of`` is a node
    id's uid."""
    kind = event.source
    source: EventSource
    if kind is EventSourceKind.FRONT_PANEL:
        control = next((t for t in controls if t.id == event.source_terminal_id), None)
        if control is not None:
            source = FrontPanelEventSource(
                control.name or str(control.direction),
                uid_of(control.id),
                control.fp_dco_uid if isinstance(control, FPTerminal) else None,
            )
        elif event.source_ddo_uid is not None:
            source = PaneEventSource(event.source_ddo_uid)
        else:
            source = UnstoredEventSource(event.source_code)
    elif kind is EventSourceKind.APPLICATION:
        source = ApplicationEventSource()
    elif kind is EventSourceKind.THIS_VI:
        source = ThisVIEventSource()
    elif kind is EventSourceKind.REGISTERED:
        source = RegisteredEventSource(event.dynamic_name, event.dyn_index)
    else:
        source = UnstoredEventSource(event.source_code)
    return NetlistEvent(
        source,
        event.type_code,
        lock_front_panel=event.lock_panel is not False,
        reg_flags_other=event.reg_flags_other,
        caption=event.caption,
    )
