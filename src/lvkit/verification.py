"""Compare existing LVKit projections and generated Python with checked evidence."""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from tempfile import TemporaryDirectory

from .build_options import BuildOptions
from .cache_paths import sha256_file
from .codegen.ast_utils import to_function_name
from .extractor import extract_llb_members
from .graph.llb_members import vi_bytes_file
from .graph.loading import load_vi_by_path
from .index.build import project_vi_facts
from .index.query import resolve_node_callee_paths
from .index.sql import query_facts
from .llb_origin import LLB_SENTINEL
from .load_mode import LoadMode
from .long_paths import extended_length
from .pipeline import generate_python
from .run_report import RunProblems, RunSettings
from .stderr_capture import capture_stdout
from .verification_manifest import (
    ArchiveCheck,
    Artifact,
    Check,
    PythonCheck,
    QueryCheck,
    VerificationManifest,
)


class VerificationStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class CheckResult:
    name: str
    kind: str
    status: VerificationStatus
    detail: str = ""


def _pinned(root: Path, artifact: Artifact) -> Path:
    path = (root / artifact.path).resolve()
    actual = sha256_file(vi_bytes_file(path))
    if actual != artifact.sha256.lower():
        raise ValueError(f"{artifact.path}: SHA-256 mismatch (found {actual})")
    return path


def _query(check: QueryCheck, root: Path, build: BuildOptions) -> None:
    paths = [_pinned(root, source) for source in check.sources]
    run = RunProblems(RunSettings(root=root, project_store=build.project_store))
    graph = run.new_graph(build=build)
    loaded = []
    for path in paths:
        _, key = load_vi_by_path(path, LoadMode(check.load_mode), graph=graph)
        if graph.is_stub(key):
            raise ValueError(f"{path.name}: source VI did not load")
        loaded.append((path, key))
    facts = [project_vi_facts(graph, key, path, root) for path, key in loaded]
    resolve_node_callee_paths(facts)
    report = run.report()
    if report.problems:
        raise ValueError("\n".join(report.summary_lines()))
    result = query_facts(facts, check.sql, row_cap=len(check.rows))
    if result.truncated or result.rows != check.rows:
        extra = " (with additional rows)" if result.truncated else ""
        raise ValueError(f"expected rows {check.rows!r}, found {result.rows!r}{extra}")


def _archive(check: ArchiveCheck, root: Path) -> None:
    source = _pinned(root, check.source)
    folder, failures = extract_llb_members(source)
    if failures:
        raise ValueError(f"{check.source.path}: {len(failures)} extraction failure(s)")
    actual = {
        file.name
        for file in folder.iterdir()
        if file.is_file() and file.name != LLB_SENTINEL
    }
    expected = check.members.keys()
    if actual != set(expected):
        raise ValueError(
            f"missing members {sorted(expected - actual)}, "
            f"extra {sorted(actual - expected)}"
        )
    for name, digest in check.members.items():
        _pinned(folder, Artifact(path=name, sha256=digest))


def _python(
    check: PythonCheck, root: Path, scratch: Path, build: BuildOptions, mode: LoadMode
) -> None:
    source = _pinned(root, check.source)
    run = RunProblems(RunSettings(root=root, project_store=build.project_store))
    generated = generate_python(
        source,
        scratch,
        mode,
        vilib_root=build.vilib_root,
        userlib_root=build.userlib_root,
        instrlib_root=build.instrlib_root,
        search_path=build.search_path,
        run=run,
    )
    report = run.report()
    if report.problems or generated["stopped"] or generated["gaps"]:
        raise ValueError("\n".join(report.summary_lines(generated["stopped"])))
    package = extended_length(generated["output_dir"])
    module = generated["vi_paths"].get(str(source))
    if module is None or not (module := extended_length(module)).is_file():
        raise ValueError("the requested VI did not generate a Python module")
    relative = module.relative_to(package).with_suffix("")
    request = {
        "package_root": str(package),
        "module": ".".join([package.name, *relative.parts]),
        "function": to_function_name(source.name),
        "cases": [
            {"inputs": c.inputs, "record_writes": c.writes is not None}
            for c in check.cases
        ],
    }
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-X",
            "utf8",
            str(Path(__file__).with_name("verification_worker.py")),
        ],
        input=json.dumps(request, allow_nan=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=scratch,
        timeout=check.timeout_seconds,
        check=False,
    )
    if proc.returncode:
        raise ValueError(
            proc.stderr.strip().splitlines()[-1] if proc.stderr else "Python failed"
        )
    cases = json.loads(proc.stdout)
    for i, (actual, expected) in enumerate(zip(cases, check.cases, strict=True), 1):
        if not _same_value(actual["output"], expected.output):
            raise ValueError(
                f"case {i}: expected {expected.output!r}, got {actual['output']!r}"
            )
        if expected.writes is not None and not _same_value(
            actual["writes"], expected.writes
        ):
            raise ValueError(f"case {i}: panel writes differ")


def _same_value(actual: object, expected: object) -> bool:
    """Keep Boolean, integer and floating-point values distinct."""
    return json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True)


def verify(
    manifest: VerificationManifest,
    root: Path,
    *,
    build: BuildOptions | None = None,
    mode: LoadMode = LoadMode.FULL,
    run_python: bool = False,
) -> list[CheckResult]:
    """Run each check against pinned sources and return one result per check."""
    build = build or BuildOptions()
    results = []
    with TemporaryDirectory(prefix="lvkit-verify-") as temp:
        for i, check in enumerate(manifest.checks):
            scratch = Path(temp) / str(i)
            scratch.mkdir()
            try:
                with capture_stdout():
                    status, detail = _check(
                        check, root, scratch, build, mode, run_python
                    )
            except Exception as exc:  # noqa: BLE001 — continue with the other checks
                status = VerificationStatus.FAILED
                detail = f"{type(exc).__name__}: {exc}"
            results.append(CheckResult(check.name, check.kind, status, detail))
    return results


def _check(
    check: Check,
    root: Path,
    scratch: Path,
    build: BuildOptions,
    mode: LoadMode,
    run_python: bool,
) -> tuple[VerificationStatus, str]:
    for artifact in check.evidence:
        _pinned(root, artifact)
    if isinstance(check, QueryCheck):
        _query(check, root, build)
    elif isinstance(check, ArchiveCheck):
        _archive(check, root)
    elif run_python:
        _python(check, root, scratch, build, mode)
        return VerificationStatus.PASSED, f"{len(check.cases)} case(s)"
    else:
        return VerificationStatus.SKIPPED, "use --run-python to execute generated code"
    return VerificationStatus.PASSED, ""
