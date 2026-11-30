"""The Self Test VIs measurement-plugin-labview calls (niDMM, niDCPower, niDigital,
niScope) run as Python on NI's packages, here stand-ins.

NI's pages give the two outputs: the self test result ('Zero indicates success' for
niDMM and niDCPower, 'passed (0) or failed (!=0)' for niDigital) and the self test
message. The packages' ``Session.self_test()``: 'Raises SelfTestError on self test
failure. Properties on exception object: code - failure code from driver, message -
status message from driver'; it returns None on a pass. The pane numbers are the ones
the measurement-plugin-labview callers record."""

from __future__ import annotations

import sys
import types
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tests.helpers import error_cluster_type, install_generated_package
from tests.vilib_caller import STRING, primitive, run_catalog_call

ERROR = error_cluster_type()
REF = primitive("Refnum")
INT = primitive("NumInt32")


class DriverError(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(f"{code}: driver failed")
        self.code = code


class SelfTestError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(f"Self-test failed with code {code}: {message}")
        self.code = code
        self.message = message


class Session:
    def __init__(self, failure: Exception | None = None) -> None:
        self.failure = failure
        self.self_tests = 0

    def self_test(self) -> None:
        self.self_tests += 1
        if self.failure is not None:
            raise self.failure


@dataclass(frozen=True)
class Driver:
    package: str
    recorded: list[str]
    # Pane indices: handle in, handle out, message, result, error in, error out.
    handle_in: int
    handle_out: int
    message: int
    result: int
    error_in: int
    error_out: int


DRIVERS = [
    Driver("nidmm", ["<instrlib>", "niDMM", "nidmm.llb", "niDMM Self-Test.vi"],
           11, 3, 4, 5, 8, 0),
    Driver("nidcpower",
           ["<instrlib>", "niDCPower", "nidcpower.llb", "niDCPower Self Test.vi"],
           11, 3, 1, 2, 8, 0),
    Driver("nidigital",
           ["<instrlib>", "niDigital", "niDigital.llb", "niDigital Self Test.vi"],
           0, 4, 8, 6, 11, 15),
    Driver("niscope",
           ["<instrlib>", "niScope", "Utility", "niScope Self Test.vi"],
           0, 4, 6, 10, 11, 15),
]  # fmt: skip
BY_ID = pytest.mark.parametrize("driver", DRIVERS, ids=lambda d: d.package)


@pytest.fixture(autouse=True)
def fake_packages(monkeypatch: pytest.MonkeyPatch) -> None:
    for package in ("nidmm", "nidcpower", "nidigital", "niscope"):
        module = types.ModuleType(package)
        errors = types.ModuleType(f"{package}.errors")
        errors.DriverError = DriverError  # type: ignore[attr-defined]
        errors.SelfTestError = SelfTestError  # type: ignore[attr-defined]
        module.errors = errors  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, package, module)
        monkeypatch.setitem(sys.modules, f"{package}.errors", errors)


def _self_test(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    driver: Driver,
    session: Session,
    error_in: Any = None,
) -> Any:
    pane = [
        (driver.error_out, "output", ERROR),
        (driver.handle_out, "output", REF),
        (driver.message, "output", STRING),
        (driver.result, "output", INT),
        (driver.error_in, "input", ERROR),
        (driver.handle_in, "input", REF),
    ]
    inputs: dict[str, tuple[int, Any]] = {"session": (driver.handle_in, REF)}
    arguments: dict[str, Any] = {"session": session}
    if error_in is not None:
        inputs["error_in"] = (driver.error_in, ERROR)
        arguments["error_in"] = error_in
    source, result = run_catalog_call(
        tmp_path,
        monkeypatch,
        driver.recorded,
        pane,
        inputs,
        {
            "handle": (driver.handle_out, REF),
            "message": (driver.message, STRING),
            "result": (driver.result, INT),
            "error": (driver.error_out, ERROR),
        },
        arguments,
    )
    assert "lvkit" not in source
    return result


@BY_ID
def test_a_passed_self_test_is_result_zero_and_returns_the_handle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, driver: Driver
) -> None:
    session = Session()
    result = _self_test(tmp_path, monkeypatch, driver, session)
    assert session.self_tests == 1
    assert result.result == 0
    assert result.message == ""
    assert result.handle is session
    assert result.error is None


@BY_ID
def test_a_failed_self_test_is_the_exceptions_code_and_message_not_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, driver: Driver
) -> None:
    session = Session(SelfTestError(1013, "check the fuse"))
    result = _self_test(tmp_path, monkeypatch, driver, session)
    assert result.result == 1013
    assert result.message == "check the fuse"
    assert result.handle is session
    assert result.error is None


@BY_ID
def test_a_driver_error_of_the_call_is_the_error_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, driver: Driver
) -> None:
    session = Session(DriverError(-1074118609))
    result = _self_test(tmp_path, monkeypatch, driver, session)
    assert result.error.code == -1074118609
    assert result.error.source == driver.recorded[-1]


@BY_ID
def test_an_error_in_skips_the_self_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, driver: Driver
) -> None:
    install_generated_package()
    from generated_package.errors import LabVIEWError

    earlier = LabVIEWError(code=5, source="earlier", message="")
    session = Session()
    result = _self_test(tmp_path, monkeypatch, driver, session, error_in=earlier)
    assert session.self_tests == 0
    assert result.error is earlier


def test_a_neighbour_without_a_catalog_entry_stays_a_gap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gaps: list[Any] = []
    with pytest.raises(NotImplementedError):
        run_catalog_call(
            tmp_path,
            monkeypatch,
            ["<instrlib>", "niDMM", "nidmm.llb", "niDMM No Such Test.vi"],
            [(0, "output", ERROR), (8, "input", ERROR), (11, "input", REF)],
            {"session": (11, REF)},
            {"error": (0, ERROR)},
            {"session": Session()},
            gaps=gaps,
            runtime_not_implemented=True,
        )
    assert gaps
