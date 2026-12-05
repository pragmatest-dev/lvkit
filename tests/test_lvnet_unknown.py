"""The one form of something lvkit does not decode, ``?(<name>=<value>)`` (spec
§2.2): the shared writer and reader, and each fact that uses it."""

from __future__ import annotations

import pytest

from lvkit.graph.lvnet_event_name import event_type_text, read_event_type
from lvkit.graph.lvnet_event_write import event_text
from lvkit.graph.lvnet_quoted import LvnetParseError
from lvkit.graph.lvnet_reconstruct_events import read_event
from lvkit.graph.lvnet_tag_text import read_tag, tag_text
from lvkit.graph.lvnet_unknown import (
    read_number,
    read_unknown,
    scan_unknown,
    unknown_text,
)
from lvkit.graph.netlist_events import NetlistEvent, UnstoredEventSource
from lvkit.refnum_tag import RefnumTag


def test_an_unknown_item_is_its_name_and_its_value_in_parentheses() -> None:
    assert unknown_text("class-id", "66") == "?(class-id=66)"
    assert read_unknown("?(class-id=66)", "class-id") == "66"
    assert read_number("?(class-id=66)", "class-id") == 66
    assert read_unknown('?(reason="a) b")', "reason") == '"a) b"'


def test_an_item_with_another_name_or_text_after_it_is_not_read() -> None:
    assert read_unknown("?(class-id=66)", "event-type") is None
    assert read_unknown("?(class-id=66) : DBL", "class-id") is None
    assert read_unknown("?", "class-id") is None
    assert scan_unknown("?(event-source=3) 'Value Change'", "event-source") == (
        "3",
        len("?(event-source=3)"),
    )


def test_a_number_item_holds_a_decimal_number() -> None:
    with pytest.raises(LvnetParseError, match="decimal"):
        read_number("?(class-id=0x42)", "class-id")


def test_an_event_type_no_name_is_known_for_is_its_hex_word() -> None:
    assert event_type_text(-2147483638) == "?(event-type=0x8000000A)"
    assert read_event_type("?(event-type=0x8000000A)") == -2147483638
    assert event_type_text(None) == "?"
    assert read_event_type("?") is None


@pytest.mark.parametrize(
    ("code", "text"),
    [
        (3, "?(event-source=3) 'Value Change'"),
        (None, "? 'Value Change'"),
    ],
)
def test_a_stored_event_source_no_word_names_keeps_its_number(
    code: int | None, text: str
) -> None:
    event = NetlistEvent(UnstoredEventSource(code), 1073741826)
    written = event_text(
        event, "event-structure#1", (), lambda _name, _uid: "", verbose=True
    )
    assert written == text
    assert read_event(written, "1", (), {}) == event


def test_a_tag_kind_no_name_is_known_for_is_its_number() -> None:
    tag = RefnumTag(tag_code=99)
    assert tag_text(tag) == "Tag(kind=?(tag-kind=99))"
    assert read_tag(tag_text(tag)) == tag
