"""The one worker process every MCP tool runs its work in.

A Python thread cannot be stopped, and the interpreter waits for running threads
when it exits, so a tool call that never finishes would keep the CPU busy and keep
the server from ever exiting. The work of each tool therefore runs in ONE
long-lived child process (spawned, never forked) that the server can kill:

* a call that outlives its time limit kills the child; the next call starts a new
  one (:class:`WorkTimedOut`);
* a call the client cancels, or the server shutting down (the client closed the
  connection), kills it too, so no child is left running;
* a child that dies on its own (killed by the system) is replaced the same way.

State a tool keeps between calls (the facts index of a project, the installed
LabVIEW found once) lives in the child's own modules: the child is long-lived, so
it persists across calls, and a replaced child fills it again on first use.

Calls are made one at a time: one child, one call.
"""

from __future__ import annotations

import asyncio
import atexit
import multiprocessing
import os
import threading
import time
from collections.abc import Callable
from multiprocessing.connection import Connection
from typing import Any

DEFAULT_TIMEOUT_S = 120.0
TIMEOUT_ENV = "LVKIT_MCP_TIMEOUT_S"

# How often a waiting call looks at the clock and its cancel flag.
_POLL_S = 0.1


class WorkTimedOut(Exception):
    """The call ran past its time limit and the worker was killed."""

    def __init__(self, seconds: float) -> None:
        super().__init__(f"ran {seconds:g} s without finishing")
        self.seconds = seconds


class WorkerStopped(Exception):
    """The worker died by itself (``exit_code`` is its status, when known)."""

    def __init__(self, exit_code: int | None) -> None:
        super().__init__(f"the worker process stopped (exit code {exit_code})")
        self.exit_code = exit_code


class CallCancelled(Exception):
    """The caller stopped waiting (the client cancelled, or the server is closing)."""


def time_limit(requested: float | None) -> float | None:
    """The seconds a call may run: the tool's ``timeout`` argument, else
    ``LVKIT_MCP_TIMEOUT_S``, else 120. ``None`` means no limit (0 asks for it)."""
    if requested is None:
        raw = os.environ.get(TIMEOUT_ENV)
        try:
            requested = float(raw) if raw else DEFAULT_TIMEOUT_S
        except ValueError:
            requested = DEFAULT_TIMEOUT_S
    return requested if requested > 0 else None


# ── the child ───────────────────────────────────────────────────────────────


def _watch_parent() -> None:
    """End this process when the server that spawned it is gone, however it died."""
    parent = multiprocessing.parent_process()
    while parent is not None and parent.is_alive():
        time.sleep(1.0)
    os._exit(0)


def _child_main(conn: Connection) -> None:
    """Serve calls until the server closes the connection."""
    # The server speaks the MCP protocol on stdout; nothing in here may write to it.
    try:
        os.dup2(2, 1)
    except OSError:
        pass
    threading.Thread(target=_watch_parent, daemon=True).start()
    while True:
        try:
            message = conn.recv()
        except (EOFError, OSError):
            return
        fn, args = message
        try:
            reply: tuple[str, Any] = ("ok", fn(*args))
        except BaseException as exc:  # noqa: BLE001 - every failure goes back
            reply = ("error", exc)
        try:
            conn.send(reply)
        except Exception as exc:  # noqa: BLE001 - result or error not picklable
            conn.send(("error", RuntimeError(f"{type(exc).__name__}: {exc}")))


# ── the server's side ───────────────────────────────────────────────────────


class Worker:
    """The child process and the calls made to it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: Any = None
        self._conn: Connection | None = None
        self._closed = False

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc is not None else None

    def _start(self) -> Connection:
        ctx = multiprocessing.get_context("spawn")
        parent_end, child_end = ctx.Pipe()
        proc = ctx.Process(
            target=_child_main, args=(child_end,), name="lvkit-mcp-worker"
        )
        proc.daemon = True
        proc.start()
        child_end.close()
        self._proc, self._conn = proc, parent_end
        return parent_end

    def kill(self) -> None:
        """Stop the child now; the next call starts a new one."""
        proc, conn = self._proc, self._conn
        self._proc = self._conn = None
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass
        if proc is not None:
            try:
                proc.kill()
                proc.join(5)
            except (OSError, ValueError):
                pass

    def close(self) -> None:
        """The server is ending: stop the child and refuse further calls."""
        self._closed = True
        self.kill()

    def call(
        self,
        fn: Callable[..., Any],
        args: tuple[Any, ...],
        limit: float | None,
        cancel: threading.Event,
    ) -> Any:
        """Run ``fn(*args)`` in the child and return its result (blocking).
        ``fn`` is a module-level function. An exception ``fn`` raised is raised
        here. The limit counts from when the child starts the call, not from when
        an earlier call let go of it."""
        while not self._lock.acquire(timeout=_POLL_S):
            if cancel.is_set() or self._closed:
                raise CallCancelled
        try:
            if cancel.is_set() or self._closed:
                raise CallCancelled
            conn = self._conn if self._conn is not None else self._start()
            try:
                conn.send((fn, args))
            except OSError:
                # A worker that died between calls: start another.
                self.kill()
                conn = self._start()
                conn.send((fn, args))
            deadline = None if limit is None else time.monotonic() + limit
            proc = self._proc
            try:
                while not conn.poll(_POLL_S):
                    if cancel.is_set() or self._closed:
                        self.kill()
                        raise CallCancelled
                    if deadline is not None and time.monotonic() > deadline:
                        self.kill()
                        assert limit is not None
                        raise WorkTimedOut(limit)
                    if not proc.is_alive():
                        raise EOFError
                kind, payload = conn.recv()
            except (EOFError, OSError, ValueError):
                # The connection ended: the worker died, or the server closed it.
                if cancel.is_set() or self._closed:
                    raise CallCancelled from None
                exit_code = proc.exitcode
                self.kill()
                raise WorkerStopped(exit_code) from None
            if kind == "error":
                raise payload
            return payload
        finally:
            self._lock.release()


_worker = Worker()
# Tests that patch the code a tool runs (which a child process does not see) run
# the work in this process instead.
_in_process = False


def set_in_process(value: bool) -> None:
    """Run the work in this process (``True``) or in the worker (``False``)."""
    global _in_process
    _in_process = value


def shutdown() -> None:
    """Stop the worker (the server is ending)."""
    _worker.close()


def reopen() -> None:
    """Stop the worker and accept calls again (a test that ran a server to its
    end)."""
    _worker.kill()
    _worker._closed = False


def worker_pid() -> int | None:
    """The worker's process id, ``None`` when none is running."""
    return _worker.pid


async def run(
    fn: Callable[..., Any], args: tuple[Any, ...], limit: float | None
) -> Any:
    """Run ``fn(*args)`` in the worker and return its result. Raises
    :class:`WorkTimedOut` past ``limit`` seconds (``None`` = no limit) and
    :class:`WorkerStopped` when the worker dies; cancelling the awaiting task
    kills the worker."""
    if _in_process:
        return await asyncio.to_thread(fn, *args)
    cancel = threading.Event()
    future = asyncio.get_running_loop().run_in_executor(
        None, _worker.call, fn, args, limit, cancel
    )
    try:
        return await future
    except asyncio.CancelledError:
        cancel.set()
        raise


atexit.register(shutdown)

__all__ = [
    "CallCancelled",
    "DEFAULT_TIMEOUT_S",
    "TIMEOUT_ENV",
    "WorkTimedOut",
    "Worker",
    "WorkerStopped",
    "reopen",
    "run",
    "set_in_process",
    "shutdown",
    "time_limit",
    "worker_pid",
]
