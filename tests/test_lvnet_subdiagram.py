"""The subdiagram line of a Disable structure (spec §8.2): what each kind writes, and
that the reader returns the frame fields the writer started from."""

from __future__ import annotations

import pytest

from lvkit.graph.lvnet_quoted import LvnetParseError
from lvkit.graph.lvnet_subdiagram import (
    SUBDIAGRAM_WORD,
    disable_frame_fields,
    read_subdiagram_header,
    subdiagram_header,
)
from lvkit.graph.netlist_models import NetlistFrame
from lvkit.models import DisableStructureKind

DIAGRAM = DisableStructureKind.DIAGRAM
CONDITIONAL = DisableStructureKind.CONDITIONAL
TYPE_SPEC = DisableStructureKind.TYPE_SPEC


def _frame(
    value: str, *, is_default: bool = False, active: bool = False
) -> NetlistFrame:
    return NetlistFrame(
        label=value, value=value, is_default=is_default, active=active, body=[]
    )


@pytest.mark.parametrize(
    ("kind", "frame", "text"),
    [
        (DIAGRAM, _frame("0", active=True), "subdiagram enabled"),
        (DIAGRAM, _frame("1"), "subdiagram disabled"),
        (CONDITIONAL, _frame('A=="x"'), 'subdiagram "A==\\"x\\""'),
        (
            CONDITIONAL,
            _frame("RUN==1", active=True),
            'subdiagram "RUN==1" with (active=True)',
        ),
        (CONDITIONAL, _frame("", is_default=True), "subdiagram default"),
        (
            CONDITIONAL,
            _frame("", is_default=True, active=True),
            "subdiagram default with (active=True)",
        ),
        (TYPE_SPEC, _frame("2"), "subdiagram 2"),
        (TYPE_SPEC, _frame("0", active=True), "subdiagram 0 with (active=True)"),
    ],
)
def test_a_subdiagram_line_is_read_back_to_the_frame_it_was_written_from(
    kind: DisableStructureKind, frame: NetlistFrame, text: str
) -> None:
    header = subdiagram_header(kind, frame)
    assert header == text
    head, active = read_subdiagram_header(
        header.removeprefix(SUBDIAGRAM_WORD + " "), "t"
    )
    position = int(frame.value) if kind is not CONDITIONAL else 0
    value, is_default, running = disable_frame_fields(kind, head, active, position, "t")
    assert (value, is_default, running) == (frame.value, frame.is_default, frame.active)


@pytest.mark.parametrize(
    ("kind", "head", "active"),
    [
        (DIAGRAM, "default", None),
        (DIAGRAM, "enabled", True),
        (CONDITIONAL, "enabled", None),
        (CONDITIONAL, "RUN==1", None),
        (TYPE_SPEC, "first", None),
        (TYPE_SPEC, '"1"', None),
    ],
)
def test_a_head_the_kind_does_not_write_is_an_error(
    kind: DisableStructureKind, head: str, active: bool | None
) -> None:
    with pytest.raises(LvnetParseError, match="subdiagram"):
        disable_frame_fields(kind, head, active, 0, "T")
