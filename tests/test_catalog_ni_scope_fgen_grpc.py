"""The NI-SCOPE and NI-FGEN VIs measurement-plugin-labview calls run as Python on
NI's niscope and nifgen packages, here stand-ins that record each call.

Each VI is matched by the file name its callers record and numbered by the
connector pane those callers' call nodes record. The Python is the package's own
(niscope.readthedocs.io and nifgen.readthedocs.io: ``Session``,
``GrpcSessionOptions``, ``SessionInitializationBehavior``, ``configure_vertical``,
``configure_trigger_edge``, ``fetch``, ``configure_standard_waveform``); a driver
failure is the package's ``DriverError`` and its ``code`` is the error out."""

from __future__ import annotations

import sys
import types
from enum import Enum
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.helpers import error_cluster_type, install_generated_package
from tests.vilib_caller import BOOL, DBL, STRING, primitive, run_catalog_call

ERROR = error_cluster_type()
REF = primitive("Refnum")
I32 = primitive("NumInt32")
U16 = primitive("NumUInt16")
CLUSTER = primitive("Cluster")
ARRAY = primitive("Array")
OPTIONS = SimpleNamespace(session_name="Name", address="host", port=1234)
SCOPE = ["<instrlib>", "niScope"]
FGEN = ["<instrlib>", "niFgen", "niFgen.llb"]


class DriverError(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(f"{code}: failed")
        self.code = code


class Behavior(Enum):
    AUTO = 0
    INITIALIZE_SERVER_SESSION = 1
    ATTACH_TO_SERVER_SESSION = 2


class Coupling(Enum):
    AC = 0
    DC = 1
    GND = 2


class TriggerCoupling(Enum):
    AC = 0
    DC = 1
    HF_REJECT = 3


class Slope(Enum):
    NEGATIVE = 0
    POSITIVE = 1


class Waveform(Enum):
    SINE = 1
    SQUARE = 2
    TRIANGLE = 3
    RAMP_UP = 4
    RAMP_DOWN = 5
    DC = 6
    NOISE = 101
    USER = 102


class Calls:
    log: list[tuple[Any, ...]] = []


class Channel:
    def __init__(self, session: Session, channels: str) -> None:
        self.session = session
        self.channels = channels

    def configure_vertical(self, **given: Any) -> None:
        self.session.fail_on("configure_vertical")
        Calls.log.append(("configure_vertical", self.channels, given))

    def configure_standard_waveform(self, *given: Any) -> None:
        self.session.fail_on("configure_standard_waveform")
        Calls.log.append(("configure_standard_waveform", self.channels, given))

    def fetch(self, num_samples: Any, timeout: Any = 5.0) -> list[Any]:
        self.session.fail_on("fetch")
        Calls.log.append(("fetch", self.channels, num_samples, timeout))
        info = SimpleNamespace(
            samples=memoryview(bytearray(16)).cast("d"),
            actual_samples=2,
            absolute_initial_x=0.5,
            relative_initial_x=-0.25,
            x_increment=0.001,
            offset=0.1,
            gain=2.0,
            reserved1=0.0,
            reserved2=0.0,
        )
        return [info]


class Channels:
    def __init__(self, session: Session) -> None:
        self.session = session

    def __getitem__(self, channels: str) -> Channel:
        return Channel(self.session, channels)


class Session:
    failing: str | None = None

    def __init__(
        self,
        resource_name: str,
        *positional: Any,
        grpc_options: Any = None,
        **given: Any,
    ) -> None:
        if resource_name == "BAD":
            raise DriverError(-200220)
        Calls.log.append(("session", resource_name, positional, given, grpc_options))
        self.channels = Channels(self)

    def fail_on(self, name: str) -> None:
        if Session.failing == name:
            raise DriverError(-1074118654)

    def close(self) -> None:
        self.fail_on("close")
        Calls.log.append(("close",))

    def abort(self) -> None:
        self.fail_on("abort")
        Calls.log.append(("abort",))

    def initiate(self) -> None:
        self.fail_on("initiate")
        Calls.log.append(("initiate",))

    def configure_trigger_edge(self, *given: Any) -> None:
        self.fail_on("configure_trigger_edge")
        Calls.log.append(("configure_trigger_edge", given))


class GrpcSessionOptions:
    def __init__(
        self, grpc_channel: Any, session_name: str, initialization_behavior: Any = None
    ) -> None:
        self.grpc_channel = grpc_channel
        self.session_name = session_name
        self.initialization_behavior = initialization_behavior


@pytest.fixture(autouse=True)
def fake_packages(monkeypatch: pytest.MonkeyPatch) -> None:
    Calls.log = []
    Session.failing = None
    grpc = types.ModuleType("grpc")
    grpc.insecure_channel = lambda target: ("channel", target)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "grpc", grpc)
    for package in ("niscope", "nifgen"):
        module = types.ModuleType(package)
        errors = types.ModuleType(f"{package}.errors")
        errors.DriverError = DriverError  # type: ignore[attr-defined]
        module.errors = errors  # type: ignore[attr-defined]
        module.Session = Session  # type: ignore[attr-defined]
        module.GrpcSessionOptions = GrpcSessionOptions  # type: ignore[attr-defined]
        module.SessionInitializationBehavior = Behavior  # type: ignore[attr-defined]
        module.VerticalCoupling = Coupling  # type: ignore[attr-defined]
        module.TriggerCoupling = TriggerCoupling  # type: ignore[attr-defined]
        module.TriggerSlope = Slope  # type: ignore[attr-defined]
        module.Waveform = Waveform  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, package, module)
        monkeypatch.setitem(sys.modules, f"{package}.errors", errors)


def _call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    recorded: list[str],
    pane: list[tuple[int, str, Any]],
    inputs: dict[str, tuple[int, Any]],
    outputs: dict[str, tuple[int, Any]],
    arguments: dict[str, Any],
    polymorphic: tuple[str, str] | None = None,
) -> Any:
    source, result = run_catalog_call(
        tmp_path,
        monkeypatch,
        recorded,
        pane,
        inputs,
        outputs,
        arguments,
        polymorphic=polymorphic,
    )
    assert "lvkit" not in source
    return result


def _error_in_value() -> Any:
    install_generated_package()
    from generated_package.errors import LabVIEWError

    return LabVIEWError(code=5, source="earlier", message="")


# ---------------------------------------------------------------- NI-SCOPE

SCOPE_INIT = [
    (0, "input", STRING),
    (1, "input", CLUSTER),
    (4, "output", REF),
    (7, "input", STRING),
    (9, "input", BOOL),
    (11, "input", ERROR),
    (15, "output", ERROR),
]


def _scope_init(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    options: Any = OPTIONS,
    resource: str = "Dev1",
    **given: Any,
) -> Any:
    inputs: dict[str, tuple[int, Any]] = {
        "resource": (0, STRING),
        "options": (1, CLUSTER),
    }
    for key, index, lv_type in (
        ("option_string", 7, STRING),
        ("reset", 9, BOOL),
        ("error_in", 11, ERROR),
    ):
        if key in given:
            inputs[key] = (index, lv_type)
    return _call(
        tmp_path,
        monkeypatch,
        [*SCOPE, "niScope Initialize for gRPC Session.vi"],
        SCOPE_INIT,
        inputs,
        {"session": (4, REF), "error": (15, ERROR)},
        {"resource": resource, "options": options, **given},
    )


def test_scope_initialize_makes_a_new_server_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _scope_init(
        tmp_path, monkeypatch, option_string="Simulate=1", reset=True
    )
    [(_, resource, positional, given, options)] = Calls.log
    assert resource == "Dev1"
    assert positional == ()
    assert given == {"reset_device": True, "options": "Simulate=1"}
    assert options.grpc_channel == ("channel", "host:1234")
    assert options.session_name == "Name"
    assert options.initialization_behavior is Behavior.INITIALIZE_SERVER_SESSION
    assert result.error is None
    assert isinstance(result.session, Session)


def test_scope_initialize_defaults_and_empty_session_name_is_the_resource_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    options = SimpleNamespace(session_name="", address="", port=0)
    _scope_init(tmp_path, monkeypatch, options)
    [(_, _, _, given, grpc_options)] = Calls.log
    assert given == {"reset_device": False, "options": ""}
    assert grpc_options.grpc_channel == ("channel", "localhost:31763")
    assert grpc_options.session_name == "Dev1"


def test_scope_initialize_driver_error_is_the_error_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _scope_init(tmp_path, monkeypatch, resource="BAD")
    assert result.error.code == -200220
    assert result.error.source == "niScope Initialize for gRPC Session.vi"
    assert result.session is None


def test_scope_initialize_skips_on_an_incoming_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    earlier = _error_in_value()
    result = _scope_init(tmp_path, monkeypatch, error_in=earlier)
    assert Calls.log == []
    assert result.error is earlier


def test_scope_attach_attaches_to_the_named_server_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _call(
        tmp_path,
        monkeypatch,
        [*SCOPE, "niScope Attach gRPC Session.vi"],
        [
            (1, "input", CLUSTER),
            (4, "output", REF),
            (11, "input", ERROR),
            (15, "output", ERROR),
        ],
        {"options": (1, CLUSTER)},
        {"session": (4, REF), "error": (15, ERROR)},
        {"options": OPTIONS},
    )
    [(_, resource, _, _, options)] = Calls.log
    assert resource == ""
    assert options.session_name == "Name"
    assert options.grpc_channel == ("channel", "host:1234")
    assert options.initialization_behavior is Behavior.ATTACH_TO_SERVER_SESSION
    assert result.error is None


def _scope_with_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    **given: Any,
) -> Any:
    inputs: dict[str, tuple[int, Any]] = {"session": (0, REF)}
    if "error_in" in given:
        inputs["error_in"] = (11, ERROR)
    return _call(
        tmp_path,
        monkeypatch,
        [*SCOPE, name],
        [(0, "input", REF), (11, "input", ERROR), (15, "output", ERROR)],
        inputs,
        {"error": (15, ERROR)},
        {"session": Session("Dev1"), **given},
    )


def test_scope_close_closes_the_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _scope_with_session(tmp_path, monkeypatch, "niScope Close.vi")
    assert Calls.log[-1] == ("close",)
    assert result.error is None


def test_scope_close_runs_on_an_incoming_error_and_keeps_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    earlier = _error_in_value()
    result = _scope_with_session(
        tmp_path, monkeypatch, "niScope Close.vi", error_in=earlier
    )
    assert Calls.log[-1] == ("close",)
    assert result.error is earlier


def test_scope_close_driver_error_is_the_error_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Session.failing = "close"
    result = _scope_with_session(tmp_path, monkeypatch, "niScope Close.vi")
    assert result.error.code == -1074118654


def test_scope_detach_leaves_the_server_session_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _scope_with_session(
        tmp_path, monkeypatch, "niScope Detach gRPC Session.vi"
    )
    assert [entry[0] for entry in Calls.log] == ["session"]
    assert result.error is None


def test_scope_configure_vertical(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pane = [
        (0, "input", REF),
        (1, "input", DBL),
        (2, "input", I32),
        (4, "output", REF),
        (5, "input", STRING),
        (7, "input", DBL),
        (9, "input", DBL),
        (11, "input", ERROR),
        (12, "input", BOOL),
        (15, "output", ERROR),
    ]
    inputs = {
        "session": (0, REF),
        "coupling": (2, I32),
        "channels": (5, STRING),
        "vrange": (7, DBL),
    }
    result = _call(
        tmp_path,
        monkeypatch,
        [*SCOPE, "niScope Configure Vertical.vi"],
        pane,
        inputs,
        {"out": (4, REF), "error": (15, ERROR)},
        {"session": Session("Dev1"), "coupling": 1, "channels": "0,1", "vrange": 10.0},
    )
    assert Calls.log[-1] == (
        "configure_vertical",
        "0,1",
        {
            "range": 10.0,
            "coupling": Coupling.DC,
            "offset": 0.0,
            "probe_attenuation": 1.0,
            "enabled": True,
        },
    )
    assert isinstance(result.out, Session)
    assert result.error is None


def test_scope_configure_vertical_driver_error_is_the_error_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Session.failing = "configure_vertical"
    result = _call(
        tmp_path,
        monkeypatch,
        [*SCOPE, "niScope Configure Vertical.vi"],
        [
            (0, "input", REF),
            (2, "input", I32),
            (5, "input", STRING),
            (7, "input", DBL),
            (15, "output", ERROR),
        ],
        {
            "session": (0, REF),
            "coupling": (2, I32),
            "channels": (5, STRING),
            "vrange": (7, DBL),
        },
        {"error": (15, ERROR)},
        {"session": Session("Dev1"), "coupling": 0, "channels": "0", "vrange": 1.0},
    )
    assert result.error.code == -1074118654


def test_scope_configure_trigger_edge_instance_of_the_polymorphic_vi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pane = [
        (0, "input", REF),
        (1, "input", I32),
        (2, "input", U16),
        (4, "output", REF),
        (5, "input", STRING),
        (7, "input", DBL),
        (11, "input", ERROR),
        (12, "input", DBL),
        (13, "input", DBL),
        (15, "output", ERROR),
    ]
    inputs = {
        "session": (0, REF),
        "slope": (1, I32),
        "coupling": (2, U16),
        "source": (5, STRING),
        "level": (7, DBL),
    }
    result = _call(
        tmp_path,
        monkeypatch,
        [*SCOPE, "niScope Configure Trigger Edge.vi"],
        pane,
        inputs,
        {"out": (4, REF), "error": (15, ERROR)},
        {
            "session": Session("Dev1"),
            "slope": 1,
            "coupling": 3,
            "source": "0",
            "level": 0.5,
        },
        polymorphic=("niScope Configure Trigger (poly).vi", "Analog Edge Ref Trigger"),
    )
    assert Calls.log[-1] == (
        "configure_trigger_edge",
        ("0", 0.5, TriggerCoupling.HF_REJECT, Slope.POSITIVE, 0.0, 0.0),
    )
    assert result.error is None


def test_scope_fetch_instance_of_the_polymorphic_vi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pane = [
        (0, "output", ERROR),
        (1, "output", ARRAY),
        (2, "output", CLUSTER),
        (3, "output", REF),
        (7, "input", DBL),
        (8, "input", ERROR),
        (9, "input", I32),
        (10, "input", STRING),
        (11, "input", REF),
    ]
    inputs = {
        "timeout": (7, DBL),
        "channels": (10, STRING),
        "session": (11, REF),
    }
    result = _call(
        tmp_path,
        monkeypatch,
        [*SCOPE, "niScope Fetch.vi"],
        pane,
        inputs,
        {"wfm": (1, ARRAY), "info": (2, CLUSTER), "error": (0, ERROR)},
        {"timeout": 2.0, "channels": "0", "session": Session("Dev1")},
        polymorphic=("niScope Fetch (poly).vi", "1D DBL"),
    )
    assert Calls.log[-1] == ("fetch", "0", None, 2.0)
    assert result.wfm == [0.0, 0.0]
    assert tuple(result.info) == (2, 0.5, -0.25, 0.001, 0.1, 2.0, 0.0, 0.0)
    assert result.error is None


def test_scope_fetch_driver_error_is_the_error_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Session.failing = "fetch"
    result = _call(
        tmp_path,
        monkeypatch,
        [*SCOPE, "niScope Fetch.vi"],
        [
            (0, "output", ERROR),
            (1, "output", ARRAY),
            (7, "input", DBL),
            (10, "input", STRING),
            (11, "input", REF),
        ],
        {"timeout": (7, DBL), "channels": (10, STRING), "session": (11, REF)},
        {"wfm": (1, ARRAY), "error": (0, ERROR)},
        {"timeout": 2.0, "channels": "0", "session": Session("Dev1")},
        polymorphic=("niScope Fetch (poly).vi", "1D DBL"),
    )
    assert result.error.code == -1074118654
    assert result.wfm is None or result.wfm == []


def test_scope_neighbour_without_a_catalog_entry_stays_a_gap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gaps: list[Any] = []
    with pytest.raises(NotImplementedError):
        run_catalog_call(
            tmp_path,
            monkeypatch,
            [*SCOPE, "niScope No Such Call.vi"],
            [(0, "input", REF), (11, "input", ERROR), (15, "output", ERROR)],
            {"session": (0, REF)},
            {"error": (15, ERROR)},
            {"session": Session("Dev1")},
            gaps=gaps,
            runtime_not_implemented=True,
        )
    assert gaps


# ---------------------------------------------------------------- NI-FGEN


def _fgen_session_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    handle_out: bool,
    **given: Any,
) -> Any:
    pane: list[tuple[int, str, Any]] = [
        (0, "output", ERROR),
        (8, "input", ERROR),
        (11, "input", REF),
    ]
    if handle_out:
        pane.append((3, "output", REF))
    inputs: dict[str, tuple[int, Any]] = {"session": (11, REF)}
    if "error_in" in given:
        inputs["error_in"] = (8, ERROR)
    return _call(
        tmp_path,
        monkeypatch,
        [*FGEN, name],
        pane,
        inputs,
        {"error": (0, ERROR)},
        {"session": Session("Dev1"), **given},
    )


def test_fgen_initialize_with_channels_makes_a_new_server_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pane = [
        (0, "output", ERROR),
        (3, "output", REF),
        (5, "input", CLUSTER),
        (7, "input", STRING),
        (8, "input", ERROR),
        (9, "input", BOOL),
        (10, "input", STRING),
        (11, "input", STRING),
    ]
    inputs = {
        "options": (5, CLUSTER),
        "option_string": (7, STRING),
        "reset": (9, BOOL),
        "channel": (10, STRING),
        "resource": (11, STRING),
    }
    result = _call(
        tmp_path,
        monkeypatch,
        [*FGEN, "niFgen Initialize With Channels for gRPC Session.vi"],
        pane,
        inputs,
        {"session": (3, REF), "error": (0, ERROR)},
        {
            "options": OPTIONS,
            "option_string": "Simulate=1",
            "reset": True,
            "channel": "0,1",
            "resource": "PXI1Slot2",
        },
    )
    [(_, resource, positional, _, options)] = Calls.log
    assert resource == "PXI1Slot2"
    assert positional == ("0,1", True, "Simulate=1")
    assert options.grpc_channel == ("channel", "host:1234")
    assert options.session_name == "Name"
    assert options.initialization_behavior is Behavior.INITIALIZE_SERVER_SESSION
    assert result.error is None
    assert isinstance(result.session, Session)


def test_fgen_initialize_driver_error_is_the_error_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _call(
        tmp_path,
        monkeypatch,
        [*FGEN, "niFgen Initialize With Channels for gRPC Session.vi"],
        [
            (0, "output", ERROR),
            (3, "output", REF),
            (5, "input", CLUSTER),
            (11, "input", STRING),
        ],
        {"options": (5, CLUSTER), "resource": (11, STRING)},
        {"session": (3, REF), "error": (0, ERROR)},
        {"options": OPTIONS, "resource": "BAD"},
    )
    assert result.error.code == -200220
    assert result.session is None


def test_fgen_attach_attaches_to_the_named_server_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _call(
        tmp_path,
        monkeypatch,
        [*FGEN, "niFgen Attach gRPC Session.vi"],
        [
            (0, "output", ERROR),
            (3, "output", REF),
            (5, "input", CLUSTER),
            (8, "input", ERROR),
        ],
        {"options": (5, CLUSTER)},
        {"session": (3, REF), "error": (0, ERROR)},
        {"options": OPTIONS},
    )
    [(_, resource, _, _, options)] = Calls.log
    assert resource == ""
    assert options.session_name == "Name"
    assert options.initialization_behavior is Behavior.ATTACH_TO_SERVER_SESSION
    assert result.error is None


def test_fgen_detach_leaves_the_server_session_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _fgen_session_call(
        tmp_path, monkeypatch, "niFgen Detach gRPC Session.vi", False
    )
    assert [entry[0] for entry in Calls.log] == ["session"]
    assert result.error is None


def test_fgen_close_closes_the_session_and_reports_a_driver_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _fgen_session_call(tmp_path, monkeypatch, "niFgen Close.vi", False)
    assert Calls.log[-1] == ("close",)
    assert result.error is None
    Session.failing = "close"
    result = _fgen_session_call(tmp_path, monkeypatch, "niFgen Close.vi", False)
    assert result.error.code == -1074118654


@pytest.mark.parametrize(
    ("name", "method"),
    [
        ("niFgen Abort Generation.vi", "abort"),
        ("niFgen Initiate Generation.vi", "initiate"),
    ],
)
def test_fgen_abort_and_initiate_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, method: str
) -> None:
    result = _fgen_session_call(tmp_path, monkeypatch, name, True)
    assert Calls.log[-1] == (method,)
    assert result.error is None
    Session.failing = method
    result = _fgen_session_call(tmp_path, monkeypatch, name, True)
    assert result.error.code == -1074118654


def test_fgen_abort_skips_on_an_incoming_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    earlier = _error_in_value()
    result = _fgen_session_call(
        tmp_path, monkeypatch, "niFgen Abort Generation.vi", True, error_in=earlier
    )
    assert [entry[0] for entry in Calls.log] == ["session"]
    assert result.error is earlier


@pytest.mark.parametrize(
    ("waveform", "member"),
    [
        (0, Waveform.SINE),
        (1, Waveform.SQUARE),
        (2, Waveform.TRIANGLE),
        (3, Waveform.RAMP_UP),
        (4, Waveform.RAMP_DOWN),
        (5, Waveform.DC),
        (6, Waveform.NOISE),
        (7, Waveform.USER),
    ],
)
def test_fgen_configure_standard_waveform(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, waveform: int, member: Waveform
) -> None:
    pane = [
        (0, "input", REF),
        (1, "input", STRING),
        (4, "output", REF),
        (5, "input", I32),
        (7, "input", DBL),
        (9, "input", DBL),
        (11, "input", ERROR),
        (12, "input", DBL),
        (13, "input", DBL),
        (15, "output", ERROR),
    ]
    inputs = {
        "session": (0, REF),
        "channel": (1, STRING),
        "waveform": (5, I32),
        "frequency": (7, DBL),
        "amplitude": (9, DBL),
    }
    result = _call(
        tmp_path,
        monkeypatch,
        [*FGEN, "niFgen Configure Standard Waveform.vi"],
        pane,
        inputs,
        {"out": (4, REF), "error": (15, ERROR)},
        {
            "session": Session("Dev1"),
            "channel": "0",
            "waveform": waveform,
            "frequency": 1000.0,
            "amplitude": 2.0,
        },
    )
    assert Calls.log[-1] == (
        "configure_standard_waveform",
        "0",
        (member, 2.0, 1000.0, 0.0, 0.0),
    )
    assert result.error is None
    assert isinstance(result.out, Session)


def test_fgen_configure_standard_waveform_driver_error_is_the_error_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Session.failing = "configure_standard_waveform"
    result = _call(
        tmp_path,
        monkeypatch,
        [*FGEN, "niFgen Configure Standard Waveform.vi"],
        [
            (0, "input", REF),
            (1, "input", STRING),
            (5, "input", I32),
            (7, "input", DBL),
            (9, "input", DBL),
            (15, "output", ERROR),
        ],
        {
            "session": (0, REF),
            "channel": (1, STRING),
            "waveform": (5, I32),
            "frequency": (7, DBL),
            "amplitude": (9, DBL),
        },
        {"error": (15, ERROR)},
        {
            "session": Session("Dev1"),
            "channel": "0",
            "waveform": 0,
            "frequency": 1.0,
            "amplitude": 1.0,
        },
    )
    assert result.error.code == -1074118654
