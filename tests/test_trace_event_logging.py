"""Generate User-Defined Trace Event (2250) is a debug log record: the trace string
is the message and the trace integer the record's ``trace_integer_value`` (not
given, ``None``, when unwired). Nothing shows until logging is turned on, as the
event shows only while a trace session runs."""

from __future__ import annotations

import logging

import pytest

from lvkit.primitive_resolver import get_resolver as primitives
from tests.primitive_caller import run_primitive
from tests.vilib_caller import I32, STRING

PANE = [(1, "input", I32), (2, "input", STRING)]


def _records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.levelno == logging.DEBUG]


def test_a_wired_trace_event_is_a_debug_record_with_its_integer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    source, _ = run_primitive(
        2250,
        PANE,
        {"code": (1, I32), "text": (2, STRING)},
        {},
        {"code": 7, "text": "50% done"},
    )
    assert "import logging" in source
    (record,) = _records(caplog)
    assert record.getMessage() == "50% done"
    assert record.trace_integer_value == 7  # type: ignore[attr-defined]


def test_an_unwired_trace_integer_is_not_given(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    run_primitive(2250, PANE, {"text": (2, STRING)}, {}, {"text": "started"})
    (record,) = _records(caplog)
    assert record.getMessage() == "started"
    assert record.trace_integer_value is None  # type: ignore[attr-defined]


def test_nothing_shows_at_the_default_logging_level(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    run_primitive(2250, PANE, {"text": (2, STRING)}, {}, {"text": "quiet"})
    assert _records(caplog) == []


def test_the_doc_page_is_the_trace_toolkits() -> None:
    entry = primitives().resolve(2250)
    assert entry is not None
    assert entry.doc_url == (
        "https://www.ni.com/docs/en-US/bundle/lvdett-api-ref/page/functions/"
        "generate-user-defined-trace-event.html"
    )
