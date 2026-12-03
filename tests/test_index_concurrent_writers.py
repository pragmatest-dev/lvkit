"""A second writer to a project's index waits for the first instead of failing:
two lvkit processes (agents, editor windows) can index one project at once, and a
large save can hold the database longer than SQLite's 5 s default wait."""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

import pytest

from lvkit.index import store


def test_a_writer_waits_out_another_writers_long_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LVKIT_CACHE_DIR", str(tmp_path / "cache"))
    project = tmp_path / "proj"
    project.mkdir()
    store._connect(project).close()  # the index exists, in WAL mode

    holder = sqlite3.connect(store.db_path(project), check_same_thread=False)
    holder.execute("BEGIN IMMEDIATE")  # another process's write in progress
    held_s = 6.0  # longer than SQLite's default 5 s wait

    def release() -> None:
        time.sleep(held_s)
        holder.rollback()
        holder.close()

    threading.Thread(target=release).start()
    started = time.monotonic()
    conn = store._connect(project)
    with conn:  # a write: needs the write lock the other process holds
        conn.execute("CREATE TABLE probe (x)")
    waited = time.monotonic() - started
    conn.close()
    assert waited >= held_s - 0.5
