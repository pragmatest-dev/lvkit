"""The spec of ``docs/_internal/design/errors-as-values.md`` as tests: one tiny
handmade VI per construct of the plan's table (``error_construct_diagrams.py``).

Every construct has two kinds of test:

* its views (describe, lvnet terse and verbose, JSON) print exactly the text
  pinned in ``error_views_expected.py``; they already show errors faithfully and
  do not change in this work;
* its generated Python is executed. An error is a value (``None`` or a
  ``LabVIEWError``), a VI's results are one frozen result object read by name
  with ``error_out`` as a field, and a LabVIEW error never raises out of the VI
  function. These fail until the work lands: each is marked
  ``xfail(strict=True)`` and loses its mark in the commit that implements its
  construct.
"""

from __future__ import annotations

import dataclasses
import errno
import inspect
import os
import stat
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from queue import Queue
from types import SimpleNamespace
from typing import Any

import pytest

import tests.error_construct_diagrams as C
from lvkit.codegen.error_flow import first_error
from lvkit.primitive_resolver import NativeError
from lvkit.vilib_resolver import VILibResolver
from tests.case_structure_fixture import FrameSpec
from tests.error_diagrams import (
    REQUIRED,
    Package,
    Project,
    failing_step,
    json_body,
    ok_step,
    project,  # noqa: F401  (the fixture)
    skipping_step,
)
from tests.error_views_expected import EXPECTED

pytestmark = pytest.mark.usefixtures("pinned_text_encoding")

Builder = Callable[[Project], str]

VIEW_CASES: dict[str, Builder] = {
    "vi_error_terminals": C.vi_error_terminals,
    "vi_error_in_required": lambda p: C.vi_error_terminals(p, REQUIRED),
    "subvi_call": C.subvi_call,
    "subvi_chain": C.subvi_chain,
    "unwired_error_in": C.unwired_error_in,
    "forked_error": C.forked_error,
    "catalog_node_skips": C.catalog_node_skips,
    "catalog_node_runs_despite_error": C.catalog_node_runs_despite_error,
    "native_failure": C.native_failure,
    "error_case_panel_fed": C.error_case_panel_fed,
    "error_case_codes": C.error_case_codes,
    "unbundle_error": C.unbundle_error,
    "status_selects_case": C.status_selects_case,
    "bundle_error": C.bundle_error,
    "merge_errors": C.merge_errors_in_order,
    "clear_errors": C.clear_errors,
    "clear_errors_code": lambda p: C.clear_errors(p, code=7),
    "error_cluster_from_error_code": C.error_cluster_from_error_code,
    "error_cluster_from_warning_code": lambda p: C.error_cluster_from_error_code(
        p, warning=True
    ),
    "simple_error_handler": C.simple_error_handler,
    "error_shift_register": C.error_shift_register,
    "error_loop_tunnel": C.error_loop_tunnel,
    "loop_stops_on_error": C.loop_stops_on_error,
    "error_constant_none": lambda p: C.error_constant(p, "none"),
    "error_constant_error": lambda p: C.error_constant(p, "error5"),
    "error_constant_warning": lambda p: C.error_constant(p, "warning5"),
    "error_local_variable": C.error_local_variable,
}


def errors_as_values(construct: str) -> pytest.MarkDecorator:
    return pytest.mark.xfail(strict=True, reason=f"errors as values: {construct}")


# =============================================================
# Views: the text every view prints today
# =============================================================


@pytest.mark.parametrize("case", sorted(VIEW_CASES))
def test_the_views_print_the_error_wires_faithfully(
    project: Project,  # noqa: F811
    case: str,
) -> None:
    name = VIEW_CASES[case](project)
    views = project.views(name)
    expected = EXPECTED[case]
    assert views.lvnet == expected["lvnet"]
    assert views.terse == expected["terse"]
    assert views.describe == expected["describe"]
    assert json_body(views) == expected["json"]


def test_every_construct_has_pinned_views() -> None:
    assert sorted(EXPECTED) == sorted(VIEW_CASES)


# =============================================================
# Generated Python: helpers
# =============================================================

# A subVI whose error out is the module global ``ERROR`` (a test sets it), that
# records every call.
CONFIGURABLE_STEP = """
    from types import SimpleNamespace

    ERROR = None
    CALLS = []

    def {fn}(x=0, error_in=None):
        CALLS.append({{"x": x, "error_in": error_in}})
        return SimpleNamespace(r=x + {add}, error_out=ERROR)
"""

# A subVI that fails the call number ``FAIL_ON`` (1-based) and skips on an incoming
# error, recording every call.
COUNTING_STEP = """
    from types import SimpleNamespace
    from .errors import LabVIEWError

    CALLS = []
    FAIL_ON = 2

    def {fn}(x=0, error_in=None):
        CALLS.append(error_in)
        assert len(CALLS) < 50, "runaway loop"
        if error_in is not None:
            return SimpleNamespace(r=0, error_out=error_in)
        if len(CALLS) == FAIL_ON:
            return SimpleNamespace(
                r=0, error_out=LabVIEWError(code=7, source="{fn}", status=True)
            )
        return SimpleNamespace(r=x, error_out=None)
"""

RECORDING_STEP = """
    from types import SimpleNamespace

    CALLS = []

    def {fn}(x=0, error_in=None):
        CALLS.append((x, error_in))
        return SimpleNamespace(r=x + {add}, error_out=error_in)
"""


def configurable_step(fn: str, add: int = 1) -> str:
    return CONFIGURABLE_STEP.format(fn=fn, add=add)


def counting_step(fn: str) -> str:
    return COUNTING_STEP.format(fn=fn)


def recording_step(fn: str, add: int = 1) -> str:
    return RECORDING_STEP.format(fn=fn, add=add)


def generate(
    project: Project,  # noqa: F811
    builder: Builder,
    stubs: dict[str, str] | None = None,
) -> Package:
    return project.generate(builder(project), stubs)


def assert_result_object(result: Any, *fields: str) -> None:
    """A VI's results are one frozen dataclass read by field name."""
    assert dataclasses.is_dataclass(result) and not isinstance(result, type)
    assert not isinstance(result, tuple)
    assert [f.name for f in dataclasses.fields(result)] == list(fields)
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(result, fields[0], None)


# =============================================================
# VI with error in / error out on its connector pane
# =============================================================


def test_a_vi_takes_error_in_and_returns_error_out(project: Project) -> None:  # noqa: F811
    package = generate(project, C.vi_error_terminals)
    parameters = inspect.signature(package.function).parameters
    assert parameters["error_in"].default is None
    assert "error_in: LabVIEWError | None=None" in package.source
    result = package.function(x=1)
    assert_result_object(result, "result", "error_out")
    assert (result.result, result.error_out) == (2, None)


def test_an_output_wired_to_nothing_returns_its_default(
    project: Project,  # noqa: F811
) -> None:
    """An indicator wired to nothing returns its default value, as in LabVIEW: 0,
    an empty string, the empty path, and no error."""
    package = generate(project, C.unwired_outputs)
    result = package.function(x=1)
    assert_result_object(result, "count", "name", "where", "error_out")
    assert (result.count, result.name, result.where, result.error_out) == (
        0,
        "",
        Path(""),
        None,
    )


def test_error_in_flows_to_error_out_and_a_plain_node_still_runs(
    project: Project,  # noqa: F811
) -> None:
    package = generate(project, C.vi_error_terminals)
    error = package.error(7)
    result = package.function(x=1, error_in=error)
    assert result.error_out is error
    assert result.result == 2


def test_a_required_error_in_has_no_default(project: Project) -> None:  # noqa: F811
    package = generate(project, lambda p: C.vi_error_terminals(p, REQUIRED))
    parameter = inspect.signature(package.function).parameters["error_in"]
    assert parameter.default is inspect.Parameter.empty
    assert package.function(1, None).error_out is None


# =============================================================
# SubVI / method call
# =============================================================


def test_a_subvi_is_called_with_error_in_and_its_error_out_is_read(
    project: Project,  # noqa: F811
) -> None:
    package = generate(project, C.subvi_call, {"step_a": recording_step("step_a")})
    step = package.stub("step_a")
    result = package.function(x=1)
    assert_result_object(result, "result", "error_out")
    assert (result.result, result.error_out) == (2, None)
    assert step.CALLS == [(1, None)]
    error = package.error(7)
    result = package.function(x=1, error_in=error)
    assert step.CALLS == [(1, None), (1, error)]
    assert result.error_out is error


def test_a_subvi_is_always_called_and_decides_whether_to_skip(
    project: Project,  # noqa: F811
) -> None:
    package = generate(project, C.subvi_call, {"step_a": skipping_step("step_a")})
    step = package.stub("step_a")
    error = package.error(7)
    result = package.function(x=1, error_in=error)
    assert step.CALLS == []
    assert (result.result, result.error_out) == (0, error)
    assert package.function(x=1).result == 2
    assert step.CALLS == [1]


def test_a_node_downstream_of_a_failure_is_skipped(project: Project) -> None:  # noqa: F811
    stubs = {
        "step_a": failing_step("step_a", 7),
        "step_b": skipping_step("step_b", 10),
    }
    package = generate(project, C.subvi_chain, stubs)
    result = package.function(x=1)
    assert package.stub("step_b").CALLS == []
    assert (result.result, result.error_out.code) == (0, 7)
    assert result.error_out.status is True


def test_a_chain_without_a_failure_runs_every_node(project: Project) -> None:  # noqa: F811
    stubs = {"step_a": ok_step("step_a"), "step_b": skipping_step("step_b", 10)}
    package = generate(project, C.subvi_chain, stubs)
    result = package.function(x=1)
    assert package.stub("step_b").CALLS == [2]
    assert (result.result, result.error_out) == (12, None)


# =============================================================
# Catalog node with error in
# =============================================================


def test_a_catalog_node_runs_inside_a_guard_on_its_error_in(
    project: Project,  # noqa: F811
    tmp_path: Path,
) -> None:
    package = generate(project, C.catalog_node_skips)
    assert "if error_in is None or not error_in.status:" in package.source
    data = tmp_path / "data.bin"
    data.write_bytes(b"12345")
    with data.open("rb") as handle:
        result = package.function(file=handle)
    assert_result_object(result, "size", "error_out")
    assert (result.size, result.error_out) == (5, None)


def test_a_skipped_catalog_node_takes_its_type_default(
    project: Project,  # noqa: F811
) -> None:
    package = generate(project, C.catalog_node_skips)
    error = package.error(7)
    # The node would fail on this object; skipped, it does not run.
    result = package.function(file=object(), error_in=error)
    assert (result.size, result.error_out) == (0, error)


def test_a_catalog_node_that_runs_despite_an_error_is_not_guarded(
    project: Project,  # noqa: F811
) -> None:
    package = generate(project, C.catalog_node_runs_despite_error)
    assert "if error_in is None or not error_in.status:" not in package.source
    error = package.error(7)
    closed: list[str] = []
    file = SimpleNamespace(name="a.txt", close=lambda: closed.append("a.txt"))
    result = package.function(file=file, error_in=error)
    assert (str(result.path), result.error_out) == ("a.txt", error)
    assert closed == ["a.txt"]


@pytest.mark.parametrize("failed", [False, True])
def test_close_file_closes_the_file_whatever_error_comes_in(
    project: Project,  # noqa: F811
    tmp_path: Path,
    failed: bool,
) -> None:
    package = generate(project, C.catalog_node_runs_despite_error)
    path = tmp_path / "a.bin"
    with path.open("wb") as file:
        error = package.error(7) if failed else None
        result = package.function(file=file, error_in=error)
        assert file.closed
    assert Path(result.path) == path
    assert result.error_out is error


# =============================================================
# Native operation that can fail
# =============================================================


def test_a_native_failure_becomes_the_error_out(
    project: Project,  # noqa: F811
    tmp_path: Path,
) -> None:
    package = generate(project, C.native_failure)
    assert "if error_in is None or not error_in.status:" in package.source
    assert "except" in package.source and "LabVIEWError(" in package.source
    result = package.function(path=tmp_path / "missing.bin")
    assert_result_object(result, "refnum", "error_out")
    assert result.refnum is None
    assert result.error_out.status is True
    assert result.error_out.code != 0
    assert result.error_out.message


def test_a_native_operation_that_works_leaves_the_error_out_empty(
    project: Project,  # noqa: F811
    tmp_path: Path,
) -> None:
    package = generate(project, C.native_failure)
    existing = tmp_path / "there.bin"
    existing.write_bytes(b"x")
    result = package.function(path=existing)
    assert result.error_out is None
    result.refnum.close()


def test_a_native_operation_does_not_run_after_an_error(
    project: Project,  # noqa: F811
    tmp_path: Path,
) -> None:
    package = generate(project, C.native_failure)
    existing = tmp_path / "there.bin"
    existing.write_bytes(b"x")
    error = package.error(7)
    result = package.function(path=existing, error_in=error)
    assert (result.refnum, result.error_out) == (None, error)


def _native_failure(package: Package, path: Path, error_in: Any = None) -> Any:
    """The error out of Open/Create/Replace File on ``path``, after checking the
    refnum is Not a Refnum and the source names the function."""
    result = package.function(path=path, error_in=error_in)
    assert result.refnum is None
    assert result.error_out.status is True
    assert result.error_out.source == "Open/Create/Replace File"
    return result.error_out


def test_a_missing_file_is_error_7(
    project: Project,  # noqa: F811
    tmp_path: Path,
) -> None:
    package = generate(project, C.native_failure)
    error = _native_failure(package, tmp_path / "missing.bin")
    assert error.code == 7
    assert "missing.bin" in error.message


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="needs a user that file permissions apply to",
)
def test_a_file_without_permission_is_error_8(
    project: Project,  # noqa: F811
    tmp_path: Path,
) -> None:
    package = generate(project, C.native_failure)
    locked = tmp_path / "locked.bin"
    locked.write_bytes(b"x")
    locked.chmod(0)
    try:
        assert _native_failure(package, locked).code == 8
    finally:
        locked.chmod(stat.S_IRUSR | stat.S_IWUSR)


def test_another_file_failure_is_the_generic_file_error_6(
    project: Project,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An ``OSError`` no listed subclass matches (a device error) is the generic
    file error. The module's ``open`` raises it, so every platform fails the same
    way (opening a folder is ``IsADirectoryError`` on Linux but
    ``PermissionError`` on Windows)."""
    package = generate(project, C.native_failure)

    def device_error(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError(errno.EIO, "I/O error")

    monkeypatch.setattr(package.module, "open", device_error, raising=False)
    assert _native_failure(package, tmp_path / "a.bin").code == 6


def test_a_failure_after_a_warning_is_the_error_out(
    project: Project,  # noqa: F811
    tmp_path: Path,
) -> None:
    """A warning does not skip the node; its own failure is an error, which is
    the first error."""
    package = generate(project, C.native_failure)
    warning = package.error(5, status=False)
    assert _native_failure(package, tmp_path / "missing.bin", warning).code == 7


def test_a_failure_the_catalog_does_not_list_stays_an_exception(
    project: Project,  # noqa: F811
) -> None:
    """Get File Size lists only ``OSError``: an object with no file number is a
    fault of the caller, raised as Python raises it."""
    package = generate(project, C.catalog_node_skips)
    with pytest.raises(AttributeError):
        package.function(file=object())


def test_a_failure_with_its_error_out_unwired_stays_an_exception(
    project: Project,  # noqa: F811
    tmp_path: Path,
) -> None:
    package = generate(project, lambda p: C.native_failure(p, error_out_wired=False))
    assert "except" not in package.source
    with pytest.raises(FileNotFoundError):
        package.function(path=tmp_path / "missing.bin")


def test_a_vilib_template_failure_becomes_the_error_out(
    project: Project,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A vi.lib template entry lists its failures as a primitive's does; a failure
    the entry gives no code for is NI's generic error 42."""
    real = VILibResolver.resolve_recorded

    def failing_entry(self: VILibResolver, recorded_path: str | None) -> Any:
        entry = real(self, recorded_path)
        if entry is None or entry.name != "Get LV Class Path":
            return entry
        return entry.model_copy(
            update={
                "python_code": "{class_path} = Path({object}.class_path)",
                "errors": [NativeError(exception="AttributeError")],
            }
        )

    monkeypatch.setattr(VILibResolver, "resolve_recorded", failing_entry)
    package = generate(project, C.vilib_template_node)
    # Which half went wrong when the call below gives the real template's result:
    # the code written (the patched entry was not read) or the module imported
    # (another module of the same name was loaded instead of this file).
    assert "thing.class_path" in package.source, package.source
    module_file = Path(package.module.__file__ or "").resolve()
    assert module_file.is_relative_to(package.root.resolve()), module_file
    found = package.function(thing=SimpleNamespace(class_path="a.lvclass"))
    assert (found.path, found.error_out) == (Path("a.lvclass"), None)
    failed = package.function(thing=object())
    assert failed.path == Path("")
    assert (failed.error_out.code, failed.error_out.source) == (42, "Get LV Class Path")
    assert failed.error_out.message


def _failing_close(closed: list[str]) -> SimpleNamespace:
    def close() -> None:
        closed.append("a.txt")
        raise OSError("disk went away")

    return SimpleNamespace(name="a.txt", close=close)


def test_a_node_that_runs_despite_an_error_reports_its_own_failure(
    project: Project,  # noqa: F811
) -> None:
    package = generate(project, C.catalog_node_runs_despite_error)
    closed: list[str] = []
    result = package.function(file=_failing_close(closed))
    assert closed == ["a.txt"]
    assert (result.error_out.code, result.error_out.source) == (6, "Close File")
    assert result.error_out.message == "disk went away"
    assert result.path == Path("")


def test_a_node_that_runs_despite_an_error_keeps_the_error_that_came_in(
    project: Project,  # noqa: F811
) -> None:
    package = generate(project, C.catalog_node_runs_despite_error)
    closed: list[str] = []
    error = package.error(7)
    result = package.function(file=_failing_close(closed), error_in=error)
    assert closed == ["a.txt"]
    assert result.error_out is error


# Shutting a queue down (Release Queue, queue.shutdown) needs Python 3.13.
needs_shutdown = pytest.mark.skipif(
    sys.version_info < (3, 13), reason="queue.shutdown needs Python 3.13"
)


def _queue_package(project: Project, prim_id: int) -> Package:  # noqa: F811
    """A package whose VI uses the queue function ``prim_id`` and also obtains a
    queue, so it has the ``queues`` module: its ``Queue`` shuts down on every
    Python version, and the VI catches that module's ``ShutDown``."""
    return generate(
        project, lambda p: C.queue_function(p, prim_id, obtains_a_queue=True)
    )


def _released(package: Package) -> Any:  # noqa: F811
    queue = package.queues.Queue()
    queue.shutdown()
    return queue


def _released_soon(package: Package) -> Any:  # noqa: F811
    """A queue released while a node waits on it."""
    queue = package.queues.Queue()
    threading.Timer(0.05, queue.shutdown).start()
    return queue


@pytest.mark.parametrize("make_queue", [_released, _released_soon])
@pytest.mark.parametrize("prim_id", [C.DEQUEUE, C.PREVIEW])
def test_taking_from_a_released_queue_is_error_1122(
    project: Project,  # noqa: F811
    prim_id: int,
    make_queue: Callable[[Package], Any],  # noqa: F811
) -> None:
    """NI: if the queue becomes invalid (released) the function stops waiting and
    returns error 1122; ``timed out?`` is TRUE on an error."""
    package = _queue_package(project, prim_id)
    result = package.function(queue=make_queue(package))
    assert (result.element, result.timed_out) == (0, True)
    assert (result.error_out.code, result.error_out.status) == (1122, True)
    assert result.error_out.message


@pytest.mark.parametrize("prim_id", [C.ENQUEUE, C.ENQUEUE_FRONT])
def test_adding_to_a_released_queue_is_error_1122(
    project: Project,  # noqa: F811
    prim_id: int,
) -> None:
    package = _queue_package(project, prim_id)
    queue = _released(package)
    result = package.function(queue=queue, element=3)
    assert result.timed_out is True
    assert result.error_out.code == 1122
    assert list(queue.queue) == []


def test_flushing_a_released_queue_is_the_generic_error_42(
    project: Project,  # noqa: F811
) -> None:
    package = _queue_package(project, C.FLUSH)
    assert package.function(queue=_released(package)).error_out.code == 42


@pytest.mark.parametrize("prim_id", [C.DEQUEUE, C.PREVIEW])
def test_taking_from_a_queue_works_with_no_error(
    project: Project,  # noqa: F811
    prim_id: int,
) -> None:
    package = generate(project, lambda p: C.queue_function(p, prim_id))
    queue: Queue[int] = Queue()
    queue.put(5)
    result = package.function(queue=queue)
    assert (result.element, result.timed_out, result.error_out) == (5, False, None)


@pytest.mark.parametrize("timed_out", [True, False])
def test_a_dequeue_timeout_is_no_error(
    project: Project,  # noqa: F811
    timed_out: bool,
) -> None:
    """NI: when the wait times out no error is returned and ``timed out?`` is
    TRUE, whether or not ``timed out?`` is wired."""
    package = generate(
        project,
        lambda p: C.queue_function(p, C.DEQUEUE, timeout=True, timed_out=timed_out),
    )
    result = package.function(queue=Queue(), timeout_ms=10)
    assert (result.element, result.error_out) == (0, None)
    if timed_out:
        assert result.timed_out is True


def test_a_queue_function_does_not_run_after_an_error(
    project: Project,  # noqa: F811
) -> None:
    package = generate(project, lambda p: C.queue_function(p, C.DEQUEUE))
    error = package.error(7)
    queue: Queue[int] = Queue()
    queue.put(5)
    result = package.function(queue=queue, error_in=error)
    assert (result.element, result.error_out) == (0, error)
    assert list(queue.queue) == [5]


# =============================================================
# Error case structure
# =============================================================


def test_an_error_case_fed_from_error_in_runs_its_error_frame(
    project: Project,  # noqa: F811
) -> None:
    package = generate(project, C.error_case_panel_fed)
    assert "error_in is not None and error_in.status" in package.source
    ok = package.function(x=1)
    assert (ok.result, ok.error_out) == (2, None)
    error = package.error(7)
    failed = package.function(x=1, error_in=error)
    assert (failed.result, failed.error_out) == (100, error)


def test_an_error_frame_that_stores_the_status_runs_for_an_error(
    project: Project,  # noqa: F811
) -> None:
    """The Error frame stores the status 1 and is not the Default frame."""
    package = generate(
        project,
        lambda p: C.error_case_panel_fed(
            p, FrameSpec(ranges=((1, 1),)), default_frame=None
        ),
    )
    assert package.function(x=1).result == 2
    error = package.error(7)
    failed = package.function(x=1, error_in=error)
    assert (failed.result, failed.error_out) == (100, error)


def test_a_warning_selects_the_no_error_frame(project: Project) -> None:  # noqa: F811
    package = generate(project, C.error_case_panel_fed)
    warning = package.error(5, status=False)
    result = package.function(x=1, error_in=warning)
    assert result.result == 2
    assert result.error_out is warning


@pytest.mark.parametrize(
    ("error", "expected"), [(None, 1), (7, 100), (9, 200), ("warning", 1)]
)
def test_an_error_case_picks_the_frame_of_the_error_code(
    project: Project,  # noqa: F811
    error: int | str | None,
    expected: int,
) -> None:
    package = generate(
        project, C.error_case_codes, {"step_a": configurable_step("step_a")}
    )
    if isinstance(error, int):
        package.stub("step_a").ERROR = package.error(error)
    elif error == "warning":
        package.stub("step_a").ERROR = package.error(5, status=False)
    result = package.function(x=1)
    assert result.result == expected
    assert result.error_out is package.stub("step_a").ERROR
    assert "== 7" in package.source


@pytest.mark.parametrize("failed", [False, True], ids=["no-error", "error"])
def test_a_node_feeding_an_error_case_runs_before_the_case(
    project: Project,  # noqa: F811
    failed: bool,
) -> None:
    """Absolute Value reads ``Step A.vi``'s ``r`` and feeds a tunnel both frames
    of the error case read; it is not on the error wire, and is still written
    before the case, as ``Step A.vi`` (on the error wire) is."""
    package = generate(
        project,
        C.error_case_reads_a_value_off_the_error_wire,
        {"step_a": configurable_step("step_a")},
    )
    compile(package.source, "err.py", "exec")
    lines = [line.strip() for line in package.source.splitlines()]
    call = lines.index("step_a_result = step_a(x=x, error_in=error_in)")
    value = lines.index("abs_x = abs(step_a_result.r)")
    case = lines.index(
        "if step_a_result.error_out is not None and step_a_result.error_out.status:"
    )
    assert call < value < case
    error = package.error(7) if failed else None
    package.stub("step_a").ERROR = error
    result = package.function(x=1)
    assert result.result == (3 if failed else 2)
    assert result.error_out is error


# =============================================================
# Unbundle / Bundle of an error
# =============================================================


@pytest.mark.parametrize(
    ("status", "code"),
    [(None, 0), (True, 7), (False, 5)],
    ids=["none", "error", "warning"],
)
def test_unbundle_reads_the_fields_of_the_error_on_its_wire(
    project: Project,  # noqa: F811
    status: bool | None,
    code: int,
) -> None:
    package = generate(project, C.unbundle_error)
    assert "error_in is not None and error_in.status" in package.source
    assert "error_in.code if error_in" in package.source
    error = None if status is None else package.error(code, status=status)
    result = package.function(error_in=error)
    assert_result_object(result, "failed", "code")
    assert (result.failed, result.code) == (bool(status), code)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (None, 1),
        (7, 100),
        ("warning", 1),
    ],
)
def test_the_status_of_an_error_selects_a_boolean_case(
    project: Project,  # noqa: F811
    error: int | str | None,
    expected: int,
) -> None:
    package = generate(project, C.status_selects_case)
    if error == "warning":
        value = package.error(5, status=False)
    else:
        value = None if error is None else package.error(error)
    assert package.function(error_in=value).result == expected


def test_bundle_builds_an_error_value(project: Project) -> None:  # noqa: F811
    package = generate(project, C.bundle_error)
    result = package.function(status=True, code=5, source="here")
    assert_result_object(result, "error_out")
    error = result.error_out
    assert isinstance(error, package.errors.LabVIEWError)
    assert (error.status, error.code, error.source) == (True, 5, "here")


def test_bundle_with_status_false_and_a_code_builds_a_warning(
    project: Project,  # noqa: F811
) -> None:
    package = generate(project, C.bundle_error)
    warning = package.function(status=False, code=5, source="here").error_out
    assert (warning.status, warning.code) == (False, 5)


def test_bundle_with_status_false_and_code_zero_is_no_error(
    project: Project,  # noqa: F811
) -> None:
    package = generate(project, C.bundle_error)
    assert package.function(status=False, code=0, source="").error_out is None


# =============================================================
# Merge Errors
# =============================================================


@pytest.mark.parametrize(
    ("a", "b", "merged_code", "merged_status"),
    [
        (7, 9, 7, True),
        (None, 9, 9, True),
        ("warning", 9, 9, True),
        ("warning", None, 5, False),
        (None, None, None, None),
    ],
    ids=["first-of-two", "second-only", "error-beats-warning", "warning", "none"],
)
def test_merge_errors_picks_the_first_error_in_input_order(
    project: Project,  # noqa: F811
    a: int | str | None,
    b: int | str | None,
    merged_code: int | None,
    merged_status: bool | None,
) -> None:
    stubs = {
        "step_a": configurable_step("step_a"),
        "step_b": configurable_step("step_b"),
        "step_c": skipping_step("step_c", 100),
    }
    package = generate(project, C.merge_errors_in_order, stubs)

    def value(spec: int | str | None) -> Any:
        if spec == "warning":
            return package.error(5, status=False)
        return None if spec is None else package.error(spec)

    package.stub("step_a").ERROR = value(a)
    package.stub("step_b").ERROR = value(b)
    result = package.function(x=1)
    error = result.error_out
    if merged_code is None:
        assert error is None
    else:
        assert (error.code, error.status) == (merged_code, merged_status)


def test_a_node_after_merge_errors_is_skipped_on_the_merged_error(
    project: Project,  # noqa: F811
) -> None:
    stubs = {
        "step_a": configurable_step("step_a"),
        "step_b": configurable_step("step_b"),
        "step_c": skipping_step("step_c", 100),
    }
    package = generate(project, C.merge_errors_in_order, stubs)
    package.stub("step_b").ERROR = package.error(9)
    result = package.function(x=1)
    assert package.stub("step_c").CALLS == []
    assert result.error_out.code == 9
    # Both branches ran: B's error did not stop A.
    assert len(package.stub("step_a").CALLS) == 1
    assert len(package.stub("step_b").CALLS) == 1


def test_a_node_after_merge_errors_runs_when_nothing_failed(
    project: Project,  # noqa: F811
) -> None:
    stubs = {
        "step_a": configurable_step("step_a"),
        "step_b": configurable_step("step_b"),
        "step_c": skipping_step("step_c", 100),
    }
    package = generate(project, C.merge_errors_in_order, stubs)
    assert package.function(x=1).result == 101
    assert "ThreadPoolExecutor" not in package.source


# =============================================================
# Clear Errors
# =============================================================


def test_clear_errors_lets_the_nodes_after_it_run(project: Project) -> None:  # noqa: F811
    stubs = {
        "step_a": failing_step("step_a", 7),
        "step_b": skipping_step("step_b", 10),
    }
    package = generate(project, C.clear_errors, stubs)
    result = package.function(x=1)
    assert package.stub("step_b").CALLS == [1]
    assert (result.result, result.error_out) == (11, None)


@pytest.mark.parametrize("full_pane", [False, True], ids=["pane", "full pane"])
@pytest.mark.parametrize(
    ("code", "cleared"), [(7, True), (9, False)], ids=["the code", "another code"]
)
def test_clear_errors_with_a_specific_code_clears_only_that_code(
    project: Project,  # noqa: F811
    code: int,
    cleared: bool,
    full_pane: bool,
) -> None:
    """The code is the input the VI's pane names, not the pane's first input."""
    stubs = {
        "step_a": failing_step("step_a", code),
        "step_b": skipping_step("step_b", 10),
    }
    package = generate(
        project, lambda p: C.clear_errors(p, code=7, full_pane=full_pane), stubs
    )
    result = package.function(x=1)
    if cleared:
        assert package.stub("step_b").CALLS == [1]
        assert result.error_out is None
    else:
        assert package.stub("step_b").CALLS == []
        assert result.error_out.code == 9


@pytest.mark.parametrize(
    ("code", "cleared"),
    [(0, True), (7, True), (9, False)],
    ids=["0 clears every error", "the code", "another code"],
)
def test_clear_errors_with_a_code_from_a_control(
    project: Project,  # noqa: F811
    code: int,
    cleared: bool,
) -> None:
    stubs = {
        "step_a": failing_step("step_a", 7),
        "step_b": skipping_step("step_b", 10),
    }
    package = generate(project, lambda p: C.clear_errors(p, code_control=True), stubs)
    result = package.function(x=1, code=code)
    assert (result.error_out is None) == cleared


def test_clear_errors_leaves_a_clean_wire_alone(project: Project) -> None:  # noqa: F811
    stubs = {"step_a": ok_step("step_a"), "step_b": ok_step("step_b", 10)}
    package = generate(project, C.clear_errors, stubs)
    assert package.function(x=1).error_out is None


def test_clear_errors_keeps_the_wire_to_the_nodes_after_it(project: Project) -> None:  # noqa: F811
    """The error out holds no error, and the code shows what it waits for."""
    stubs = {"step_a": ok_step("step_a"), "step_b": ok_step("step_b", 10)}
    source = generate(project, C.clear_errors, stubs).source
    assert "cleared_error = LabVIEWError.clear(step_a_result.error_out)" in source
    assert "step_b(x=x, error_in=cleared_error)" in source


def test_a_cleared_error_stays_an_input_of_merge_errors(project: Project) -> None:  # noqa: F811
    """Step C waits for Step B through the cleared error, and gets only Step A's."""
    stubs = {
        "step_a": failing_step("step_a", 5),
        "step_b": failing_step("step_b", 7),
        "step_c": skipping_step("step_c", 10),
    }
    package = generate(project, C.clear_errors_before_merge, stubs)
    assert "cleared_error = LabVIEWError.clear(step_b_result.error_out)" in (
        package.source
    )
    assert "(step_a_result.error_out, cleared_error)" in package.source
    assert package.function(x=1).error_out.code == 5


def test_clear_errors_with_no_reader_writes_nothing(project: Project) -> None:  # noqa: F811
    source = generate(
        project, C.clear_errors_at_the_end, {"step_a": ok_step("step_a")}
    ).source
    assert "cleared_error" not in source


# =============================================================
# Error Cluster From Error Code
# =============================================================


@pytest.mark.parametrize(
    ("code", "expected"), [(0, None), (5, (True, 5))], ids=["zero", "code"]
)
def test_error_cluster_from_error_code_builds_the_error(
    project: Project,  # noqa: F811
    code: int,
    expected: tuple[bool, int] | None,
) -> None:
    package = generate(project, C.error_cluster_from_error_code)
    result = package.function(code=code)
    assert_result_object(result, "error_out")
    if expected is None:
        assert result.error_out is None
    else:
        error = result.error_out
        assert (error.status, error.code) == expected


def test_error_cluster_from_error_code_is_a_warning_when_asked(
    project: Project,  # noqa: F811
) -> None:
    package = generate(
        project, lambda p: C.error_cluster_from_error_code(p, warning=True)
    )
    error = package.function(code=5).error_out
    assert (error.status, error.code) == (False, 5)
    assert package.function(code=0).error_out is None


# =============================================================
# Simple Error Handler
# =============================================================


def test_simple_error_handler_reports_the_error_without_a_dialog(
    project: Project,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    package = generate(project, C.simple_error_handler)
    capsys.readouterr()  # what generating printed
    clean = package.function()
    assert_result_object(clean, "failed", "code", "error_out")
    assert (clean.failed, clean.code, clean.error_out) == (False, 0, None)
    error = package.error(7)
    result = package.function(error_in=error)
    assert (result.failed, result.code, result.error_out) == (True, 7, error)
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""
    assert "RuntimeError" not in package.source


def test_simple_error_handler_reports_its_error_code_when_no_error_came_in(
    project: Project,  # noqa: F811
) -> None:
    """NI: when error in has no error, the VI tests error code; a nonzero code is
    an error, from error source. An error in wins over the code; a warning on
    error in with code 0 flows on."""
    package = generate(project, lambda p: C.simple_error_handler(p, with_code=True))
    fields = ("failed", "code", "source", "error_out")
    found = package.function(error_code=7, error_source="my step")
    assert_result_object(found, *fields)
    error = found.error_out
    assert (error.status, error.code, error.source) == (True, 7, "my step")
    assert (found.failed, found.code, found.source) == (True, 7, "my step")

    incoming = package.error(9)
    result = package.function(error_in=incoming, error_code=7, error_source="mine")
    assert (result.failed, result.code, result.error_out) == (True, 9, incoming)

    clean = package.function()
    assert (clean.failed, clean.code, clean.source, clean.error_out) == (
        False,
        0,
        "",
        None,
    )
    warning = package.error(5, status=False)
    result = package.function(error_in=warning)
    assert (result.failed, result.code, result.error_out) == (False, 5, warning)


def test_simple_error_handler_without_an_error_code_writes_no_code_test(
    project: Project,  # noqa: F811
) -> None:
    package = generate(project, C.simple_error_handler)
    assert "!= 0" not in package.source
    assert "LabVIEWError(" not in package.source


# =============================================================
# Loops
# =============================================================


def test_an_error_shift_register_keeps_the_loop_going_and_skips_later_calls(
    project: Project,  # noqa: F811
) -> None:
    package = generate(
        project, C.error_shift_register, {"step_a": counting_step("step_a")}
    )
    step = package.stub("step_a")
    result = package.function(x=5)
    assert_result_object(result, "result", "error_out")
    assert len(step.CALLS) == 3
    assert step.CALLS[:2] == [None, None]
    assert step.CALLS[2].code == 7
    assert (result.result, result.error_out.code) == (5, 7)


def test_an_error_shift_register_starts_from_the_error_in(
    project: Project,  # noqa: F811
) -> None:
    package = generate(
        project, C.error_shift_register, {"step_a": counting_step("step_a")}
    )
    error = package.error(9)
    result = package.function(x=5, error_in=error)
    assert package.stub("step_a").CALLS == [error, error, error]
    assert result.error_out is error


def test_a_shift_register_that_starts_from_no_error_forgets_the_last_call(
    project: Project,  # noqa: F811
) -> None:
    package = generate(
        project,
        lambda p: C.no_error_in_a_shift_register(p, "start"),
        {"step_a": counting_step("step_a")},
    )
    step = package.stub("step_a")
    assert package.function(x=5).error_out.code == 7
    package.function(x=5)
    assert len(step.CALLS) == 6
    assert step.CALLS[3] is None


def test_no_error_wired_to_the_right_of_a_shift_register_clears_it(
    project: Project,  # noqa: F811
) -> None:
    package = generate(
        project,
        lambda p: C.no_error_in_a_shift_register(p, "next"),
        {"step_a": recording_step("step_a")},
    )
    error = package.error(9)
    assert package.function(x=5, error_in=error).error_out is None
    assert package.stub("step_a").CALLS == [(1, error), (1, None), (1, None)]


@pytest.mark.parametrize(("kind", "count"), [("forLoop", 3), ("whileLoop", 1)])
def test_an_indexing_tunnel_collects_no_error(
    project: Project,  # noqa: F811
    kind: str,
    count: int,
) -> None:
    package = generate(project, lambda p: C.no_error_array_from_a_loop(p, kind))
    assert package.function().errors == [None] * count


def test_an_error_goes_through_a_loop_by_tunnels(project: Project) -> None:  # noqa: F811
    package = generate(
        project, C.error_loop_tunnel, {"step_a": recording_step("step_a")}
    )
    step = package.stub("step_a")
    assert package.function(x=3).error_out is None
    error = package.error(7)
    result = package.function(x=3, error_in=error)
    assert step.CALLS == [(1, None), (1, error)]
    assert result.error_out is error


def test_a_while_loop_stops_when_its_stop_terminal_gets_an_error(
    project: Project,  # noqa: F811
) -> None:
    package = generate(
        project, C.loop_stops_on_error, {"step_a": counting_step("step_a")}
    )
    package.stub("step_a").FAIL_ON = 3
    result = package.function(x=5)
    assert len(package.stub("step_a").CALLS) == 3
    assert result.error_out.code == 7
    error = "step_a_result.error_out"
    assert f"if {error} is not None and {error}.status:\n" in package.source


# =============================================================
# Forked error wire, unwired error in
# =============================================================


@pytest.mark.parametrize("failing", ["a", "b"])
def test_every_branch_of_a_forked_error_wire_runs(
    project: Project,  # noqa: F811
    failing: str,
) -> None:
    stubs = {
        "step_a": configurable_step("step_a", 1),
        "step_b": configurable_step("step_b", 10),
    }
    package = generate(project, C.forked_error, stubs)
    package.stub(f"step_{failing}").ERROR = package.error(7)
    result = package.function(x=1)
    assert_result_object(result, "result_a", "result_b", "error_out_a", "error_out_b")
    assert (result.result_a, result.result_b) == (2, 11)
    assert (result.error_out_a is None) == (failing != "a")
    assert (result.error_out_b is None) == (failing != "b")
    assert "concurrent" not in package.source


def test_both_branches_of_a_forked_error_wire_receive_the_error_in(
    project: Project,  # noqa: F811
) -> None:
    stubs = {"step_a": recording_step("step_a"), "step_b": recording_step("step_b")}
    package = generate(project, C.forked_error, stubs)
    error = package.error(7)
    package.function(x=1, error_in=error)
    assert package.stub("step_a").CALLS == [(1, error)]
    assert package.stub("step_b").CALLS == [(1, error)]


def test_a_node_with_an_unwired_error_in_runs_after_a_failure(
    project: Project,  # noqa: F811
) -> None:
    stubs = {
        "step_a": failing_step("step_a", 7),
        "step_b": skipping_step("step_b", 10),
    }
    package = generate(project, C.unwired_error_in, stubs)
    result = package.function(x=1)
    assert package.stub("step_b").CALLS == [0]
    assert (result.result, result.error_out) == (10, None)


# =============================================================
# Error constant, error local variable
# =============================================================


@pytest.mark.parametrize(
    ("kind", "expected"),
    [("none", None), ("error5", (True, 5)), ("warning5", (False, 5))],
)
def test_an_error_constant_is_its_value(
    project: Project,  # noqa: F811
    kind: str,
    expected: tuple[bool, int] | None,
) -> None:
    package = generate(project, lambda p: C.error_constant(p, kind))
    error = package.function().error_out
    if expected is None:
        assert error is None
    else:
        assert (error.status, error.code) == expected


def test_an_error_local_variable_is_a_function_variable(
    project: Project,  # noqa: F811
) -> None:
    package = generate(
        project, C.error_local_variable, {"step_a": skipping_step("step_a")}
    )
    step = package.stub("step_a")
    result = package.function(x=1)
    assert_result_object(result, "result", "error_out")
    assert (result.result, result.error_out, step.CALLS) == (2, None, [1])
    error = package.error(7)
    result = package.function(x=1, error_in=error)
    assert (result.error_out, step.CALLS) == (error, [1])


# =============================================================
# What does not change
# =============================================================


def test_a_gap_still_raises_not_implemented_at_run_time(
    project: Project,  # noqa: F811
) -> None:
    """An unknown primitive is a gap: generation warns and the node raises
    ``NotImplementedError``, whatever the error in."""
    from tests.error_diagrams import I32, Vi

    vi = Vi(C.NAME)
    x = vi.control("x", I32, REQUIRED)
    result = vi.indicator("result", I32)
    node = vi.primitive(99999, [("out", 0, I32, True), ("in", 1, I32, False)])
    vi.wire(x, node["in"])
    vi.wire(node["out"], result)
    project.add(vi)
    package = project.generate(C.NAME)
    with pytest.raises(NotImplementedError):
        package.function(x=1)


def test_a_loop_stop_wired_to_a_gap_nodes_error_out_keeps_its_stop_test(
    project: Project,  # noqa: F811
) -> None:
    """A gap node binds every output, its error out too, to ``None`` before its
    ``raise``; a While Loop whose stop terminal reads that error out still tests
    it."""
    from tests.error_diagrams import ERR, I32, Vi

    vi = Vi(C.NAME)
    x = vi.control("x", I32, REQUIRED)
    result = vi.indicator("result", I32)
    loop = vi.loop("whileLoop")
    with vi.inside(loop.scopes[0]):
        node = vi.primitive(
            99999, [("error out", 0, ERR, True), ("error in", 1, ERR, False)]
        )
    vi.wire(node["error out"], loop.faces[0])
    vi.wire(x, result)
    project.add(vi)
    package = project.generate(C.NAME)
    stop = next(
        line.strip()
        for line in package.source.splitlines()
        if line.strip().startswith("if ") and line.strip().endswith(".status:")
    )
    error = stop.removeprefix("if ").split(" is not None")[0]
    assert f"{error} = None" in package.source
    with pytest.raises(NotImplementedError):
        package.function(x=1)


@needs_shutdown
def test_release_queue_runs_after_a_failed_node_and_keeps_its_error(
    project: Project,  # noqa: F811
) -> None:
    package = generate(
        project, C.release_queue_after_step, {"step_a": failing_step("step_a", 7)}
    )
    assert "if error_in is None or not error_in.status:" not in package.source
    queue: Queue[int] = Queue()
    result = package.function(x=1, queue=queue)
    assert queue.is_shutdown
    assert (result.error_out.code, result.error_out.status) == (7, True)


@needs_shutdown
def test_release_queue_passes_no_error_when_nothing_failed(
    project: Project,  # noqa: F811
) -> None:
    package = generate(
        project, C.release_queue_after_step, {"step_a": ok_step("step_a")}
    )
    queue: Queue[int] = Queue()
    result = package.function(x=1, queue=queue)
    assert queue.is_shutdown
    assert result.error_out is None


def test_release_queue_of_no_queue_releases_nothing(
    project: Project,  # noqa: F811
) -> None:
    """Release Queue runs even after an error, when the Obtain Queue before it
    was skipped and the queue is None: nothing to release, the error passes."""
    package = generate(
        project, C.release_queue_after_step, {"step_a": failing_step("step_a", 7)}
    )
    result = package.function(x=1, queue=None)
    assert (result.error_out.code, result.error_out.status) == (7, True)


def test_the_error_of_a_node_that_runs_despite_an_error_is_the_first_one() -> None:
    expression = first_error("incoming", "own")
    error = SimpleNamespace(status=True, code=7)
    warning = SimpleNamespace(status=False, code=5)
    own = SimpleNamespace(status=True, code=9)

    def value(incoming: Any, own_error: Any) -> Any:
        return eval(expression, {"incoming": incoming, "own": own_error})  # noqa: S307

    assert value(error, own) is error
    assert value(None, own) is own
    assert value(warning, own) is own
    assert value(warning, None) is warning
    assert value(None, None) is None
    assert first_error("None", "own") == "own"
