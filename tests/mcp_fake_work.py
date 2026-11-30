"""Work functions the MCP worker tests send to the worker process (it imports this
module by name, so it holds only the standard library)."""

from __future__ import annotations

import os
import time

_calls = 0


def echo(value: str) -> dict[str, str]:
    return {"value": value}


def count_calls() -> dict[str, int]:
    """How many calls this process has served: state a worker keeps."""
    global _calls
    _calls += 1
    return {"calls": _calls, "pid": os.getpid()}


def slow(seconds: float) -> dict[str, float]:
    time.sleep(seconds)
    return {"slept": seconds}


def busy(seconds: float) -> dict[str, float]:
    """Compute without ever waiting (a runaway call), for ``seconds``."""
    end = time.monotonic() + seconds
    n = 0
    while time.monotonic() < end:
        n += 1
    return {"spun": float(n)}


def bad_argument() -> dict[str, str]:
    raise ValueError("no such thing")
