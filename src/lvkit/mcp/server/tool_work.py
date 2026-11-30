"""Run a tool's work in the worker and turn a call that cannot finish into the
tool's usual answer: its result with the problem in the one problem list.

A call stopped at its time limit, or whose worker the system killed, is a problem
of the VI (or project) the tool was about, not a failed call: the client gets
``status`` ``Stopped`` and the problem, the same shape as a VI that cannot be read
(``problems.stopped_on``), and the next call works.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ...run_report import ProblemKind, ProblemStage
from . import worker
from .problems import new_run, with_problems


def _stopped_text(doing: str, what: str, seconds: float) -> str:
    return (
        f"Stopped {doing} {what} after {seconds:g} s: it had not finished. "
        "Pass a longer limit as this tool's `timeout` argument (in seconds), or "
        f"set the environment variable {worker.TIMEOUT_ENV}; 0 means no limit."
    )


async def run_tool_work(
    fn: Callable[..., dict[str, Any]],
    args: tuple[Any, ...],
    *,
    timeout: float | None,
    path: Path | str,
    stage: ProblemStage,
    doing: str,
) -> dict[str, Any]:
    """The result of ``fn(*args)`` run in the worker. ``path`` is the VI, library
    or project the call is about, ``doing`` what the tool does to it (``"rendering"``)
    for the problem's text."""
    limit = worker.time_limit(timeout)
    try:
        return await worker.run(fn, args, limit)
    except worker.WorkTimedOut as stopped:
        run = new_run(path)
        run.fail(
            path,
            stage,
            TimeoutError(_stopped_text(doing, Path(path).name, stopped.seconds)),
            kind=ProblemKind.TIME_LIMIT,
        )
        return with_problems({}, run, stopped=True)
    except worker.WorkerStopped as died:
        run = new_run(path)
        run.fail(
            path,
            stage,
            RuntimeError(
                f"The worker process stopped while {doing} {Path(path).name} "
                f"(exit code {died.exit_code}); the next call starts a new one."
            ),
        )
        return with_problems({}, run, stopped=True)
