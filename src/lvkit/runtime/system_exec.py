"""NI vi.lib System Exec VI, as NI's public page describes it
(labview-api-ref, ``vi-lib/platform/system-llb/system-exec-vi.html``)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import NamedTuple


class SystemExecResult(NamedTuple):
    """What System Exec returns."""

    standard_output: str
    standard_error: str
    return_code: int


def system_exec(
    command_line: str,
    wait_until_completion: bool = True,
    standard_input: str = "",
    working_directory: str | Path | None = None,
) -> SystemExecResult:
    """Run ``command_line`` through the system shell, from ``working_directory``
    when given. When ``wait_until_completion``, ``standard_input`` is its
    standard input and the result carries its standard output, standard error
    and exit code. Otherwise the command runs in the background and the result
    is two empty strings and 0."""
    cwd = None if working_directory is None else str(working_directory)
    if not wait_until_completion:
        subprocess.Popen(
            command_line,
            shell=True,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return SystemExecResult("", "", 0)
    completed = subprocess.run(
        command_line,
        shell=True,
        cwd=cwd,
        input=standard_input,
        capture_output=True,
        text=True,
        errors="replace",
    )
    return SystemExecResult(completed.stdout, completed.stderr, completed.returncode)
