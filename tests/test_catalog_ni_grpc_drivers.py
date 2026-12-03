"""The NI-DMM, NI-DCPower and NI-Digital VIs measurement-plugin-labview calls run as
Python on NI's packages (nidmm, nidcpower, nidigital), here stand-ins that record
each call.

NI's Python gRPC Support pages (nidmm.readthedocs.io/en/latest/grpc_session_options
.html and the same page of nidcpower and nidigital): a session is made from a
``grpc.Channel`` passed to ``GrpcSessionOptions(grpc_channel, session_name,
initialization_behavior)``. NI's grpc-device wiki, "Sharing Driver Sessions Between
Clients": Initialize for gRPC Session is INITIALIZE_SERVER_SESSION, Attach gRPC
Session is ATTACH_TO_SERVER_SESSION, Detach discards the session object without
``close()`` and Close calls ``session.close()``. The pane numbers are the ones the
measurement-plugin-labview callers record."""

from __future__ import annotations

import sys
import types
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from lvkit.codegen.native_failure import GENERIC_ERROR_CODE
from lvkit.models import ClusterField, LVType, LVTypeKind
from tests.helpers import error_cluster_type, install_generated_package
from tests.vilib_caller import (
    BOOL,
    DBL,
    PATH,
    STRING,
    U32,
    primitive,
    run_catalog_call,
)

ERROR = error_cluster_type()
REF = primitive("Refnum")
ARRAY = primitive("Array")
OPTIONS = LVType(
    kind=LVTypeKind.CLUSTER,
    fields=[
        ClusterField(name="session name", type=STRING),
        ClusterField(name="address (localhost)", type=STRING),
        ClusterField(name="port (31763)", type=U32),
    ],
)
CLOSE_ERROR = 5


class DriverError(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(f"{code}: driver failed")
        self.code = code


class RpcError(Exception):
    pass


class Behavior(Enum):
    AUTO = 0
    INITIALIZE_SERVER_SESSION = 1
    ATTACH_TO_SERVER_SESSION = 2


class Function(Enum):
    DC_VOLTS = 1
    AC_VOLTS = 2
    DC_CURRENT = 3
    AC_CURRENT = 4
    TWO_WIRE_RES = 5
    FOUR_WIRE_RES = 101
    DIODE = 1002
    FREQ = 104
    PERIOD = 105
    AC_VOLTS_DC_COUPLED = 1001
    CAPACITANCE = 1005
    INDUCTANCE = 1006
    TEMPERATURE = 108


@dataclass
class Fake:
    """What one test's stand-in packages saw."""

    sessions: list[Any]
    channels: list[str]


class FakeSites:
    def __init__(self, session: FakeSession) -> None:
        self.session = session

    def __getitem__(self, site_list: str) -> Any:
        return SimpleNamespace(
            burst_pattern=lambda *args: self.session.burst(site_list, *args)
        )


class FakeSession:
    def __init__(self, resource_name: str, **keywords: Any) -> None:
        if resource_name == "BAD":
            raise DriverError(-1074118609)
        if keywords["grpc_options"].session_name == "RPC":
            raise RpcError("ALREADY_EXISTS")
        self.resource_name = resource_name
        self.keywords = keywords
        self.calls: list[tuple[Any, ...]] = []
        self.sites = FakeSites(self)

    def close(self) -> None:
        self.calls.append(("close",))
        raise_if = getattr(self, "fail_close", False)
        if raise_if:
            raise DriverError(-CLOSE_ERROR)

    def configure_measurement_digits(self, *args: Any) -> None:
        self.calls.append(("configure_measurement_digits", *args))

    def load_specifications_levels_and_timing(self, **keywords: Any) -> None:
        self.calls.append(("load", keywords))

    def burst_pattern(self, *args: Any) -> dict[int, bool]:
        return self.burst("*", *args)

    def burst(self, sites: str, *args: Any) -> dict[int, bool]:
        self.calls.append(("burst", sites, *args))
        return {1: True, 0: False}


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Fake:
    seen = Fake(sessions=[], channels=[])

    grpc = types.ModuleType("grpc")

    def insecure_channel(target: str, **keywords: Any) -> Any:
        seen.channels.append(target)
        return SimpleNamespace(target=target)

    grpc.insecure_channel = insecure_channel  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "grpc", grpc)
    for module_name in ("nidmm", "nidcpower", "nidigital"):
        module = types.ModuleType(module_name)
        errors = types.ModuleType(f"{module_name}.errors")
        errors.DriverError = DriverError  # type: ignore[attr-defined]
        errors.RpcError = RpcError  # type: ignore[attr-defined]
        module.errors = errors  # type: ignore[attr-defined]

        def session(resource_name: str, **keywords: Any) -> FakeSession:
            made = FakeSession(resource_name, **keywords)
            seen.sessions.append(made)
            return made

        module.Session = session  # type: ignore[attr-defined]
        module.GrpcSessionOptions = lambda channel, name, **kw: SimpleNamespace(  # type: ignore[attr-defined]
            grpc_channel=channel, session_name=name, **kw
        )
        module.SessionInitializationBehavior = Behavior  # type: ignore[attr-defined]
        module.Function = Function  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, module_name, module)
        monkeypatch.setitem(sys.modules, f"{module_name}.errors", errors)
    return seen


@dataclass(frozen=True)
class Driver:
    module: str
    folder: str
    llb: str
    init: str
    attach: str
    detach: str
    close: str
    # The pane: (error out, error in, instrument handle in or out) of the VIs that
    # carry a handle, and the indices of the initialize and attach VIs.
    close_pane: tuple[int, int, int]
    init_pane: dict[str, int]
    attach_pane: dict[str, int]

    def recorded(self, name: str) -> list[str]:
        return ["<instrlib>", self.folder, self.llb, name]


DMM = Driver(
    "nidmm", "niDMM", "nidmm.llb",
    "niDMM Initialize for gRPC Session.vi", "niDMM Attach gRPC Session.vi",
    "niDMM Detach gRPC Session.vi", "niDMM Close.vi",
    (0, 8, 11),
    {"error_out": 0, "handle": 3, "option": 7, "error_in": 8, "reset": 9,
     "options": 10, "resource": 11},
    {"error_out": 0, "handle": 3, "error_in": 8, "options": 10},
)  # fmt: skip
DCPOWER = Driver(
    "nidcpower", "niDCPower", "nidcpower.llb",
    "niDCPower Initialize With Independent Channels for gRPC session.vi",
    "niDCPower Attach gRPC session.vi", "niDCPower Detach gRPC session.vi",
    "niDCPower Close.vi",
    (0, 8, 11),
    {"error_out": 0, "handle": 3, "option": 7, "error_in": 8, "reset": 9,
     "options": 10, "resource": 11},
    {"error_out": 0, "handle": 3, "error_in": 8, "options": 10},
)  # fmt: skip
DIGITAL = Driver(
    "nidigital", "niDigital", "niDigital.llb",
    "niDigital Initialize for gRPC Session.vi", "niDigital Attach gRPC Session.vi",
    "niDigital Detach gRPC Session.vi", "niDigital Close.vi",
    (15, 11, 0),
    {"error_out": 15, "handle": 4, "option": 1, "error_in": 11, "reset": 7,
     "options": 2, "resource": 0},
    {"error_out": 15, "handle": 4, "error_in": 11, "options": 5},
)  # fmt: skip
DRIVERS = [DMM, DCPOWER, DIGITAL]
BY_ID = pytest.mark.parametrize("driver", DRIVERS, ids=lambda d: d.module)


def _initialize(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    driver: Driver,
    options: Any,
    resource: str = "PXI1Slot2",
    option_string: str = "",
    reset: bool = False,
    call_by_reference: bool = False,
    error_in: Any = None,
):
    p = driver.init_pane
    pane = [
        (p["error_out"], "output", ERROR),
        (p["handle"], "output", REF),
        (p["option"], "input", STRING),
        (p["error_in"], "input", ERROR),
        (p["reset"], "input", BOOL),
        (p["options"], "input", OPTIONS),
        (p["resource"], "input", REF),
    ]
    inputs: dict[str, tuple[int, LVType]] = {
        "options": (p["options"], OPTIONS),
        "resource": (p["resource"], REF),
        "option": (p["option"], STRING),
        "reset": (p["reset"], BOOL),
    }
    arguments = {
        "options": options,
        "resource": resource,
        "option": option_string,
        "reset": reset,
    }
    if error_in is not None:
        inputs["error_in"] = (p["error_in"], ERROR)
        arguments["error_in"] = error_in
    return run_catalog_call(
        tmp_path,
        monkeypatch,
        driver.recorded(driver.init),
        pane,
        inputs,
        {"handle": (p["handle"], REF), "error": (p["error_out"], ERROR)},
        arguments,
        call_by_reference=call_by_reference,
    )


def _attach(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    driver: Driver,
    options: Any,
    call_by_reference: bool = False,
):
    p = driver.attach_pane
    pane = [
        (p["error_out"], "output", ERROR),
        (p["handle"], "output", REF),
        (p["error_in"], "input", ERROR),
        (p["options"], "input", OPTIONS),
    ]
    return run_catalog_call(
        tmp_path,
        monkeypatch,
        driver.recorded(driver.attach),
        pane,
        {"options": (p["options"], OPTIONS)},
        {"handle": (p["handle"], REF), "error": (p["error_out"], ERROR)},
        {"options": options},
        call_by_reference=call_by_reference,
    )


def _handle_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    driver: Driver,
    name: str,
    session: Any,
    call_by_reference: bool = False,
    error_in: Any = None,
):
    error_out, error_in_index, handle = driver.close_pane
    pane = [
        (error_out, "output", ERROR),
        (error_in_index, "input", ERROR),
        (handle, "input", REF),
    ]
    inputs: dict[str, tuple[int, LVType]] = {"session": (handle, REF)}
    arguments: dict[str, Any] = {"session": session}
    if error_in is not None:
        inputs["error_in"] = (error_in_index, ERROR)
        arguments["error_in"] = error_in
    return run_catalog_call(
        tmp_path,
        monkeypatch,
        driver.recorded(name),
        pane,
        inputs,
        {"error": (error_out, ERROR)},
        arguments,
        call_by_reference=call_by_reference,
    )


def _cluster(name: str = "MySession", address: str = "host", port: int = 5000):
    return SimpleNamespace(session_name=name, address=address, port=port)


@BY_ID
def test_initialize_makes_a_new_server_session_from_a_channel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, driver: Driver
) -> None:
    source, result = _initialize(
        tmp_path,
        monkeypatch,
        driver,
        _cluster(),
        option_string="Simulate=1",
        reset=True,
    )
    made = fake.sessions[0]
    assert fake.channels == ["host:5000"]
    assert made.resource_name == "PXI1Slot2"
    keywords = made.keywords
    options = keywords.pop("grpc_options")
    assert options.session_name == "MySession"
    assert options.initialization_behavior is Behavior.INITIALIZE_SERVER_SESSION
    assert options.grpc_channel.target == "host:5000"
    assert keywords.pop("options") == "Simulate=1"
    assert keywords.pop("reset_device", keywords.pop("reset", None)) is True
    assert keywords.get("independent_channels", True) is True
    assert result.handle is made
    assert result.error is None
    assert "lvkit" not in source


@BY_ID
def test_an_empty_session_name_is_the_resource_name_and_the_defaults_connect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, driver: Driver
) -> None:
    _initialize(tmp_path, monkeypatch, driver, _cluster("", "", 0))
    assert fake.channels == ["localhost:31763"]
    assert fake.sessions[0].keywords["grpc_options"].session_name == "PXI1Slot2"


@BY_ID
def test_a_cluster_without_names_is_read_by_position(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, driver: Driver
) -> None:
    _initialize(tmp_path, monkeypatch, driver, ("n", "10.0.0.5", 5001))
    assert fake.channels == ["10.0.0.5:5001"]
    assert fake.sessions[0].keywords["grpc_options"].session_name == "n"


@BY_ID
def test_an_initialize_driver_error_is_the_error_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, driver: Driver
) -> None:
    _, result = _initialize(tmp_path, monkeypatch, driver, _cluster(), resource="BAD")
    assert result.error.code == -1074118609
    assert result.error.source == driver.init
    assert result.handle is None


@BY_ID
def test_a_server_failure_is_the_generic_error_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, driver: Driver
) -> None:
    _, result = _initialize(tmp_path, monkeypatch, driver, _cluster("RPC"))
    assert result.error.code == GENERIC_ERROR_CODE
    assert result.handle is None


@BY_ID
def test_an_error_in_skips_the_initialize(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, driver: Driver
) -> None:
    install_generated_package()
    from generated_package.errors import LabVIEWError

    earlier = LabVIEWError(code=5, source="earlier", message="")
    _, result = _initialize(tmp_path, monkeypatch, driver, _cluster(), error_in=earlier)
    assert fake.sessions == []
    assert result.error is earlier


@BY_ID
def test_attach_attaches_to_the_named_server_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, driver: Driver
) -> None:
    _, result = _attach(tmp_path, monkeypatch, driver, _cluster("Shared", "", 0))
    made = fake.sessions[0]
    options = made.keywords["grpc_options"]
    assert made.resource_name == ""
    assert options.session_name == "Shared"
    assert options.initialization_behavior is Behavior.ATTACH_TO_SERVER_SESSION
    assert fake.channels == ["localhost:31763"]
    assert result.handle is made
    assert result.error is None


@BY_ID
def test_a_failed_attach_is_the_error_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, driver: Driver
) -> None:
    _, result = _attach(tmp_path, monkeypatch, driver, _cluster("RPC"))
    assert result.error.code == GENERIC_ERROR_CODE
    assert result.error.source == driver.attach
    assert result.handle is None


@BY_ID
def test_close_closes_the_server_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, driver: Driver
) -> None:
    session = FakeSession("x", grpc_options=SimpleNamespace(session_name="s"))
    _, result = _handle_call(tmp_path, monkeypatch, driver, driver.close, session)
    assert session.calls == [("close",)]
    assert result.error is None


@BY_ID
def test_a_close_driver_error_is_the_error_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, driver: Driver
) -> None:
    session = FakeSession("x", grpc_options=SimpleNamespace(session_name="s"))
    session.fail_close = True  # type: ignore[attr-defined]
    _, result = _handle_call(tmp_path, monkeypatch, driver, driver.close, session)
    assert result.error.code == -CLOSE_ERROR
    assert result.error.source == driver.close


@BY_ID
def test_detach_discards_the_session_without_closing_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, driver: Driver
) -> None:
    session = FakeSession("x", grpc_options=SimpleNamespace(session_name="s"))
    _, result = _handle_call(tmp_path, monkeypatch, driver, driver.detach, session)
    assert session.calls == []
    assert result.error is None


@BY_ID
def test_an_error_in_skips_the_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, driver: Driver
) -> None:
    install_generated_package()
    from generated_package.errors import LabVIEWError

    earlier = LabVIEWError(code=5, source="earlier", message="")
    session = FakeSession("x", grpc_options=SimpleNamespace(session_name="s"))
    _, result = _handle_call(
        tmp_path, monkeypatch, driver, driver.close, session, error_in=earlier
    )
    assert session.calls == []
    assert result.error is earlier


@BY_ID
def test_a_call_by_reference_node_that_chooses_each_vi_runs_the_same_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, driver: Driver
) -> None:
    _initialize(tmp_path, monkeypatch, driver, _cluster(), call_by_reference=True)
    assert fake.sessions[-1].keywords["grpc_options"].initialization_behavior is (
        Behavior.INITIALIZE_SERVER_SESSION
    )
    _attach(tmp_path, monkeypatch, driver, _cluster(), call_by_reference=True)
    assert fake.sessions[-1].keywords["grpc_options"].initialization_behavior is (
        Behavior.ATTACH_TO_SERVER_SESSION
    )
    session = FakeSession("x", grpc_options=SimpleNamespace(session_name="s"))
    _handle_call(
        tmp_path, monkeypatch, driver, driver.close, session, call_by_reference=True
    )
    assert session.calls == [("close",)]
    detached = FakeSession("x", grpc_options=SimpleNamespace(session_name="s"))
    _handle_call(
        tmp_path, monkeypatch, driver, driver.detach, detached, call_by_reference=True
    )
    assert detached.calls == []


@BY_ID
def test_a_call_by_reference_of_a_vi_the_catalog_lacks_stays_a_gap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, driver: Driver
) -> None:
    gaps: list[Any] = []
    with pytest.raises(NotImplementedError):
        run_catalog_call(
            tmp_path,
            monkeypatch,
            driver.recorded("No Such Session.vi"),
            [(0, "output", ERROR)],
            {},
            {"error": (0, ERROR)},
            {},
            gaps=gaps,
            runtime_not_implemented=True,
            call_by_reference=True,
        )
    assert gaps
    assert "is not loaded with this VI" in gaps[0].message


# --- niDMM Config Measurement (Digits) ---------------------------------------

FUNCTIONS = [
    (0, "DC_VOLTS"), (1, "AC_VOLTS"), (2, "DC_CURRENT"), (3, "AC_CURRENT"),
    (4, "TWO_WIRE_RES"), (5, "FOUR_WIRE_RES"), (6, "DIODE"), (7, "FREQ"),
    (8, "PERIOD"), (9, "AC_VOLTS_DC_COUPLED"), (10, "CAPACITANCE"),
    (11, "INDUCTANCE"), (12, "TEMPERATURE"),
]  # fmt: skip


@pytest.mark.parametrize(("item", "member"), FUNCTIONS)
def test_config_measurement_digits_takes_the_function_by_its_label(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, item: int, member: str
) -> None:
    session = FakeSession("x", grpc_options=SimpleNamespace(session_name="s"))
    function = primitive("NumUInt16")
    _, result = run_catalog_call(
        tmp_path,
        monkeypatch,
        DMM.recorded("niDMM Configure Measurement Digits.vi"),
        [
            (0, "output", ERROR), (3, "output", REF), (6, "input", DBL),
            (7, "input", DBL), (8, "input", ERROR), (10, "input", function),
            (11, "input", REF),
        ],
        {
            "span": (6, DBL), "digits": (7, DBL), "function": (10, function),
            "session": (11, REF),
        },
        {"out": (3, REF), "error": (0, ERROR)},
        {"span": 0.02, "digits": 5.5, "function": item, "session": session},
        polymorphic=("niDMM Config Measurement.vi", "Digits"),
    )  # fmt: skip
    assert session.calls == [
        ("configure_measurement_digits", Function[member], 0.02, 5.5)
    ]
    assert result.out is session
    assert result.error is None


# --- niDigital -----------------------------------------------------------------


def _digital_pane() -> dict[str, Any]:
    return {"error_out": 15, "error_in": 11, "handle": 0, "out": 4}


def test_burst_pattern_pass_fail_returns_the_site_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake
) -> None:
    session = FakeSession("x", grpc_options=SimpleNamespace(session_name="s"))
    _, result = run_catalog_call(
        tmp_path,
        monkeypatch,
        DIGITAL.recorded("niDigital Burst Pattern (Pass Fail).vi"),
        [
            (0, "input", REF), (1, "input", STRING), (2, "input", BOOL),
            (4, "output", REF), (5, "input", STRING), (7, "input", DBL),
            (8, "output", ARRAY), (11, "input", ERROR), (15, "output", ERROR),
        ],
        {
            "session": (0, REF), "label": (1, STRING), "sites": (5, STRING),
            "timeout": (7, DBL),
        },
        {"out": (4, REF), "passed": (8, ARRAY), "error": (15, ERROR)},
        {"session": session, "label": "start", "sites": "site1,site0", "timeout": 3.5},
        polymorphic=("niDigital Burst Pattern.vi", "Pass Fail"),
    )  # fmt: skip
    assert session.calls == [("burst", "site1,site0", "start", True, True, 3.5)]
    assert result.passed == [True, False]
    assert result.out is session
    assert result.error is None


def test_burst_pattern_pass_fail_with_no_sites_bursts_all_sites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake
) -> None:
    session = FakeSession("x", grpc_options=SimpleNamespace(session_name="s"))
    run_catalog_call(
        tmp_path,
        monkeypatch,
        DIGITAL.recorded("niDigital Burst Pattern (Pass Fail).vi"),
        [(0, "input", REF), (1, "input", STRING), (15, "output", ERROR)],
        {"session": (0, REF), "label": (1, STRING)},
        {"error": (15, ERROR)},
        {"session": session, "label": "start"},
        polymorphic=("niDigital Burst Pattern.vi", "Pass Fail"),
    )
    assert session.calls == [("burst", "*", "start", True, True, 10.0)]


def _load(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    variant: str,
    kind: LVType,
    values: tuple[Any, Any, Any],
    poly: tuple[str, str] | None,
):
    session = FakeSession("x", grpc_options=SimpleNamespace(session_name="s"))
    name = f"niDigital Load Specifications Levels and Timing ({variant}).vi"
    _, result = run_catalog_call(
        tmp_path,
        monkeypatch,
        DIGITAL.recorded(name),
        [
            (0, "input", REF), (4, "output", REF), (5, "input", kind),
            (7, "input", kind), (9, "input", kind), (11, "input", ERROR),
            (15, "output", ERROR),
        ],
        {
            "session": (0, REF), "specs": (5, kind), "levels": (7, kind),
            "timing": (9, kind),
        },
        {"out": (4, REF), "error": (15, ERROR)},
        {
            "session": session, "specs": values[0], "levels": values[1],
            "timing": values[2],
        },
        polymorphic=poly,
    )  # fmt: skip
    return session, result


@pytest.mark.parametrize("by_selector", [False, True])
def test_load_specifications_levels_and_timing_single_loads_each_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake, by_selector: bool
) -> None:
    poly = (
        ("niDigital Load Specifications Levels and Timing.vi", "Single")
        if by_selector
        else None
    )
    session, result = _load(
        tmp_path, monkeypatch, "Single", PATH,
        (Path("/p/spec.specs"), Path("/p/levels.digilevels"), Path("/p/t.digitiming")),
        poly,
    )  # fmt: skip
    assert session.calls == [
        (
            "load",
            {
                "specifications_file_paths": str(Path("/p/spec.specs")),
                "levels_file_paths": str(Path("/p/levels.digilevels")),
                "timing_file_paths": str(Path("/p/t.digitiming")),
            },
        )
    ]
    assert result.out is session
    assert result.error is None


def test_load_specifications_levels_and_timing_multiple_loads_each_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: Fake
) -> None:
    session, _ = _load(
        tmp_path, monkeypatch, "Multiple", ARRAY,
        ([Path("/a.specs"), Path("/b.specs")], [Path("/l.digilevels")], []),
        ("niDigital Load Specifications Levels and Timing.vi", "Multiple"),
    )  # fmt: skip
    assert session.calls == [
        (
            "load",
            {
                "specifications_file_paths": [
                    str(Path("/a.specs")),
                    str(Path("/b.specs")),
                ],
                "levels_file_paths": [str(Path("/l.digilevels"))],
                "timing_file_paths": [],
            },
        )
    ]
