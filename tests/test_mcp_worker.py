"""Every MCP tool runs its work in one long-lived worker process: a call that
cannot finish is stopped and answered as a problem, the next call works, and
closing the server leaves no worker running."""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import pytest

from lvkit.mcp import server as srv
from lvkit.mcp.server import worker
from lvkit.mcp.server.tool_work import run_tool_work
from lvkit.run_report import ProblemKind, ProblemStage

from . import mcp_fake_work

pytestmark = pytest.mark.mcp_worker

CORPUS = Path(__file__).parent / "corpus" / "issues"
DECORATED = CORPUS / "32" / "comments-and-decorations.vi"


def _run(coro: Coroutine[Any, Any, Any]) -> Any:
    return asyncio.run(coro)


def _alive(pid: int) -> bool:
    """Whether process ``pid`` is still running. On Windows ``os.kill(pid, 0)``
    terminates the process instead of probing it, so ask Windows for its exit
    code (259, STILL_ACTIVE, while it runs)."""
    if sys.platform == "win32":
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _gone_within(pid: int, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return not _alive(pid)


def test_a_result_and_a_state_come_back_from_the_worker() -> None:
    assert _run(worker.run(mcp_fake_work.echo, ("hi",), None)) == {"value": "hi"}
    first = _run(worker.run(mcp_fake_work.count_calls, (), None))
    second = _run(worker.run(mcp_fake_work.count_calls, (), None))
    assert (first["calls"], second["calls"]) == (1, 2)
    assert first["pid"] == second["pid"] != os.getpid()


def test_a_bad_argument_is_raised_to_the_caller() -> None:
    with pytest.raises(ValueError, match="no such thing"):
        _run(worker.run(mcp_fake_work.bad_argument, (), None))
    assert _run(worker.run(mcp_fake_work.echo, ("after",), None))["value"] == "after"


@pytest.mark.parametrize("fake", [(mcp_fake_work.slow), (mcp_fake_work.busy)])
def test_a_call_past_its_limit_is_a_problem_and_the_next_call_works(fake: Any) -> None:
    """A waiting call and a call that computes without waiting are both stopped."""
    before = _run(worker.run(mcp_fake_work.count_calls, (), None))
    started = time.monotonic()
    result = _run(
        run_tool_work(
            fake,
            (60.0,),
            timeout=1,
            path=DECORATED,
            stage=ProblemStage.RENDER,
            doing="rendering",
        )
    )
    assert time.monotonic() - started < 10
    assert result["status"] == "Stopped"
    (problem,) = result["problems"]
    assert problem["kind"] == ProblemKind.TIME_LIMIT.value
    assert problem["stage"] == "render"
    reason = problem["reason"]
    assert "rendering comments-and-decorations.vi" in reason
    assert "after 1 s" in reason
    assert "`timeout` argument" in reason and worker.TIMEOUT_ENV in reason
    # The next call runs on a new worker: its state starts again.
    after = _run(worker.run(mcp_fake_work.count_calls, (), None))
    assert after["calls"] == 1 and after["pid"] != before["pid"]
    assert not _alive(before["pid"])


def test_the_limit_comes_from_the_argument_then_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(worker.TIMEOUT_ENV, raising=False)
    assert worker.time_limit(None) == 120.0
    assert worker.time_limit(5) == 5
    assert worker.time_limit(0) is None
    monkeypatch.setenv(worker.TIMEOUT_ENV, "7")
    assert worker.time_limit(None) == 7.0
    assert worker.time_limit(30) == 30
    monkeypatch.setenv(worker.TIMEOUT_ENV, "0")
    assert worker.time_limit(None) is None
    monkeypatch.setenv(worker.TIMEOUT_ENV, "soon")
    assert worker.time_limit(None) == 120.0


def test_a_cancelled_call_kills_the_worker() -> None:
    async def scenario() -> int:
        task = asyncio.ensure_future(worker.run(mcp_fake_work.busy, (3600.0,), None))
        while worker.worker_pid() is None:
            await asyncio.sleep(0.05)
        pid = worker.worker_pid()
        assert pid is not None
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return pid

    pid = _run(scenario())
    assert _gone_within(pid, 5)


def test_shutdown_with_a_busy_worker_ends_it_within_seconds() -> None:
    failures: list[BaseException] = []

    def call() -> None:
        try:
            asyncio.run(worker.run(mcp_fake_work.busy, (3600.0,), None))
        except BaseException as exc:  # noqa: BLE001
            failures.append(exc)

    thread = threading.Thread(target=call)
    thread.start()
    while worker.worker_pid() is None:
        time.sleep(0.05)
    pid = worker.worker_pid()
    assert pid is not None
    started = time.monotonic()
    worker.shutdown()
    thread.join(10)
    assert not thread.is_alive()
    assert time.monotonic() - started < 5
    assert _gone_within(pid, 5)
    assert failures and isinstance(failures[0], worker.CallCancelled)


def _rpc(method: str, params: dict[str, Any], id_: int | None = None) -> bytes:
    message: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params}
    if id_ is not None:
        message["id"] = id_
    return (json.dumps(message) + "\n").encode()


def test_closing_the_connection_ends_the_server_and_its_busy_worker(
    tmp_path: Path,
) -> None:
    pid_file = tmp_path / "worker.pid"
    env = {**os.environ, "BUSY_PID_FILE": str(pid_file)}
    server = subprocess.Popen(
        [sys.executable, "-m", "tests.mcp_busy_server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=Path(__file__).parent.parent,
        env=env,
    )
    assert server.stdin is not None
    try:
        server.stdin.write(
            _rpc(
                "initialize",
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "0"},
                },
                1,
            )
        )
        server.stdin.write(_rpc("notifications/initialized", {}))
        server.stdin.write(_rpc("tools/call", {"name": "run_forever"}, 2))
        server.stdin.flush()
        end = time.monotonic() + 60
        while not pid_file.exists() and time.monotonic() < end:
            time.sleep(0.1)
        assert pid_file.exists(), "the worker never started"
        time.sleep(0.2)
        worker_pid = int(pid_file.read_text(encoding="utf-8"))
        assert _alive(worker_pid)
        started = time.monotonic()
        # A client that goes away closes both ends of the connection.
        server.stdin.close()
        assert server.stdout is not None
        server.stdout.close()
        server.wait(timeout=15)
        assert time.monotonic() - started < 10
        assert _gone_within(worker_pid, 5)
    finally:
        if server.poll() is None:
            server.kill()
            server.wait()


def test_the_tools_run_through_the_worker_and_the_index_stays_in_it(
    tmp_path: Path,
) -> None:
    """A real tool: the answer is what the tool gives in the test process, and an
    index built by one call is the one the next call queries."""
    project = tmp_path / "proj"
    project.mkdir()
    (project / DECORATED.name).write_bytes(DECORATED.read_bytes())

    async def scenario() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        read = await srv.read_vi(str(project / DECORATED.name), no_auto_vilib=True)
        built = await srv.index(str(project), no_auto_vilib=True)
        answer = await srv.query(
            "SELECT COUNT(*) AS n FROM vi", project=str(project), no_auto_vilib=True
        )
        return read, built, answer

    read, built, answer = _run(scenario())
    assert read["status"] == "Complete" and "body" in read
    assert built["vis"] == 1 and built["status"] == "Complete"
    assert answer["rows"] == [[1]] and answer["status"] == "Complete"
    assert worker.worker_pid() is not None
