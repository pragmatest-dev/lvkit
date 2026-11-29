"""An MCP server with one extra tool whose work never finishes, for the test that
closes the connection while the worker is busy. The worker's process id goes to
the file named by ``BUSY_PID_FILE`` once the worker runs."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from lvkit.mcp.server import main, mcp, worker
from tests import mcp_fake_work


@mcp.tool()
async def run_forever() -> dict[str, float]:
    """A call that does not finish."""
    return await worker.run(mcp_fake_work.busy, (3600.0,), None)


def _report_worker_pid() -> None:
    while worker.worker_pid() is None:
        time.sleep(0.05)
    Path(os.environ["BUSY_PID_FILE"]).write_text(
        str(worker.worker_pid()), encoding="utf-8"
    )


if __name__ == "__main__":
    threading.Thread(target=_report_worker_pid, daemon=True).start()
    main()
