"""A timestamp as ISO 8601 UTC text, with the fewest fraction digits that read back
to the stored fraction (spec §10.3), and the inverse.

LabVIEW stores whole seconds since 1904-01-01 UTC and a fraction of 2^-64 s
(``timestamp_value``). The text is the date and time in UTC, ``Z``, and as many
decimals of the second as it takes to name that fraction.
"""

from __future__ import annotations

from fractions import Fraction

import hightime

from ..timestamp_value import (
    EPOCH_1904,
    timestamp_from_parts,
    timestamp_parts,
)
from .lvnet_quoted import LvnetParseError

_FRACTION_UNITS = 2**64
# 2^-64 s is finer than 10^-19 s, so this many decimals always name any fraction.
_MAX_DECIMALS = 20
_DATE_TIME_SEP = "T"
_ZONE = "Z"
_POINT = "."


def _decimals(fraction: int) -> str:
    """The fewest decimals of a second that round to the stored ``fraction`` of
    2^-64 s; empty for no fraction."""
    exact = Fraction(fraction, _FRACTION_UNITS)
    for count in range(_MAX_DECIMALS + 1):
        scaled = round(exact * 10**count)
        if scaled >= 10**count:
            continue
        if round(Fraction(scaled, 10**count) * _FRACTION_UNITS) == fraction:
            return f"{scaled:0{count}d}" if count else ""
    raise AssertionError("20 decimals name any fraction of 2^-64 s")


def timestamp_iso(value: hightime.datetime) -> str:
    """``1904-01-01T00:00:00Z``, with decimals of the second after the seconds when
    ``value`` has a fraction."""
    seconds, fraction = timestamp_parts(value)
    whole = EPOCH_1904 + hightime.timedelta(seconds=seconds)
    decimals = _decimals(fraction)
    shown = f"{_POINT}{decimals}" if decimals else ""
    return (
        f"{whole.year:04d}-{whole.month:02d}-{whole.day:02d}{_DATE_TIME_SEP}"
        f"{whole.hour:02d}:{whole.minute:02d}:{whole.second:02d}{shown}{_ZONE}"
    )


def read_timestamp_iso(text: str) -> hightime.datetime:
    """The timestamp ``text`` writes; the inverse of ``timestamp_iso``."""
    date, sep, rest = text.partition(_DATE_TIME_SEP)
    clock, zone, _ = rest.partition(_ZONE)
    whole_clock, _, decimals = clock.partition(_POINT)
    try:
        year, month, day = (int(part) for part in date.split("-"))
        hour, minute, second = (int(part) for part in whole_clock.split(":"))
        fraction = (
            round(Fraction(int(decimals), 10 ** len(decimals)) * _FRACTION_UNITS)
            if decimals
            else 0
        )
        moment = hightime.datetime(year, month, day, hour, minute, second, tzinfo=None)
    except ValueError:
        raise LvnetParseError(f"{text!r} is not an ISO 8601 UTC time") from None
    if not sep or not zone or rest.partition(_ZONE)[2]:
        raise LvnetParseError(f"{text!r} is not an ISO 8601 UTC time ending in Z")
    delta = moment - hightime.datetime(1904, 1, 1)
    value = timestamp_from_parts(delta.days * 86400 + delta.seconds, fraction)
    if value is None:
        raise LvnetParseError(f"{text!r} is outside the times a timestamp holds")
    return value
