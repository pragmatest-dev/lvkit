"""Codegen must be byte-for-byte reproducible across processes.

Node UIDs live in per-VI sets whose iteration order is randomized by
PYTHONHASHSEED between processes. If any ordering-sensitive step (operation
order, parallel-tier membership, inner-structure ordering, variable naming)
iterates such a set, the generated source changes from run to run. This test
generates the same VI under several hash seeds and asserts identical output.

``test TCX read (installed 71).vi`` is chosen because it emits a
concurrent.futures parallel tier — the exact path where independent
operations used to come out in set order. (It's a plain VI, not a class
member — .lvclass entry points make generate_python.py expand and emit a
wrapper for the *whole* class, which as of this writing has a real,
independently-tracked hashseed-order bug in one sibling method's parallel-
tier grouping; using a plain VI here keeps this test scoped to the ordering
path it's meant to cover.)
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.samples import SAMPLES_ROOT

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "generate_python.py"
# A permissively-licensed (BSD-3-Clause) VI that emits a parallel
# (ThreadPoolExecutor) tier.
PARALLEL_VI = (
    SAMPLES_ROOT
    / "JKI-EasyXML"
    / "Source"
    / "Fast Parser"
    / "test TCX read (installed 71).vi"
)


def _generate(vi: Path, out_dir: Path, hashseed: str) -> str:
    env = {**os.environ, "PYTHONHASHSEED": hashseed}
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            str(vi),
            "-o",
            str(out_dir),
        ],
        check=False,
        capture_output=True,
        env=env,
        cwd=REPO,
    )
    assert proc.returncode in (0, 3), proc.stderr  # 3: partial, a gap warned
    return "\n".join(
        f"# === {p.relative_to(out_dir)} ===\n{p.read_text(encoding='utf-8')}"
        for p in sorted(out_dir.rglob("*.py"))
    )


@pytest.mark.skipif(not PARALLEL_VI.exists(), reason="sample VI not present")
@pytest.mark.needs_samples
def test_codegen_is_hashseed_independent(tmp_path):
    outputs = [
        _generate(PARALLEL_VI, tmp_path / f"seed_{seed}", seed)
        for seed in ("0", "1", "12345")
    ]
    assert outputs[0], "expected generated Python output"
    # Every seed must produce identical source — the codegen must not depend on
    # hash-randomized iteration order (tier composition, sequential emission
    # order, imports, etc.).
    assert outputs[1] == outputs[0]
    assert outputs[2] == outputs[0]


# A While Loop whose iteration terminal is read through a last-value output
# tunnel. The loop's terminal list carries clump terminals in set order; the
# test pins that the iteration terminal (``value = i``) is the same one under
# every hash seed.
ITERATION_VI = (
    SAMPLES_ROOT
    / "JKI-State-Machine-Objects"
    / "src"
    / "Dependency"
    / "Declare Dependency.vi"
)


@pytest.mark.needs_samples
@pytest.mark.skipif(not ITERATION_VI.exists(), reason="sample VI not present")
def test_loop_iteration_terminal_is_hashseed_independent(tmp_path):
    outputs = [
        _generate(ITERATION_VI, tmp_path / f"seed_{seed}", seed)
        for seed in ("1", "2", "3")
    ]
    assert "value = i" in outputs[0]
    assert outputs[1] == outputs[0]
    assert outputs[2] == outputs[0]
