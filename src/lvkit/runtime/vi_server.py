"""VI Server: opening a VI by path or name, and calling it asynchronously.

A VI reference is the generated function of the VI. ``open_vi_reference`` finds
the function through ``_vi_registry``, the module lvkit writes next to the
generated VIs, and imports its module with ``importlib`` the first time it is
asked for -- LabVIEW loads a VI the same way, when a reference to it is opened.
A statically linked VI reference is the same function, imported at the top of
the module.

``call_by_reference`` and ``start_async_call`` pass each argument by the
connector-pane index of the terminal it is wired to and take the outputs back
by index; ``_vi_registry.LAYOUTS`` says which parameter and which result item
each index is. ``start_async_call`` runs the function on an ``asyncio`` event
loop of its own and returns at once, like LabVIEW's Start Asynchronous Call. A
reference opened with the "call and collect" option (0x100) keeps each started
call until ``wait_on_async_call`` collects it; any other reference is "call and
forget" and keeps nothing. Both follow NI's pages for Open VI Reference, Start
Asynchronous Call and Wait On Asynchronous Call (labview-api-ref
``functions/open-vi-reference.html`` and ``vi-lib/dlg-ctls-llb/``).
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import os
import queue
import threading
from collections.abc import Callable
from concurrent.futures import Future
from types import ModuleType
from typing import Any

from lvkit.labview_error import LabVIEWError

# Open VI Reference option flag: the reference is prepared to collect the
# outputs of an asynchronous call with Wait On Asynchronous Call.
OPTION_CALL_AND_COLLECT = 0x100

# LabVIEW error code for a VI that is not in memory and not on disk (NI:
# error 7, "file not found").
ERROR_VI_NOT_FOUND = 7

# A call started with Start Asynchronous Call: the running call and the
# connector-pane index of each item it returns.
_StartedCall = tuple["Future[Any]", tuple[int, ...]]

_lock = threading.Lock()
_loop: asyncio.AbstractEventLoop | None = None

# The calls started and not yet collected, per reference (the VI's function). A
# Wait On Asynchronous Call may run before its Start, so each queue blocks the
# waiter until a call is started.
_started: dict[Callable[..., Any], queue.Queue[_StartedCall]] = {}

# The references opened to call and collect.
_collecting: set[Callable[..., Any]] = set()


def _vi_function(
    registry: ModuleType, vi_path: str | os.PathLike[str]
) -> Callable[..., Any]:
    """The function of the VI named or located by ``vi_path``, imported."""
    key = os.fspath(vi_path)
    entry = registry.BY_PATH.get(os.path.normcase(os.path.normpath(key)))
    if entry is None:
        entry = registry.BY_NAME.get(key)
    if entry is None:
        raise LabVIEWError(
            ERROR_VI_NOT_FOUND,
            "Open VI Reference",
            f"no generated VI is named or located {key!r}",
        )
    module_name, function_name = entry
    package = registry.__package__
    module = (
        importlib.import_module(f".{module_name}", package=package)
        if package
        else importlib.import_module(module_name)
    )
    return getattr(module, function_name)  # type: ignore[no-any-return]


def open_vi_reference(
    registry: ModuleType,
    vi_path: str | os.PathLike[str] | Callable[..., Any],
    options: int = 0,
) -> Callable[..., Any]:
    """The reference to the VI at ``vi_path`` (a path, or a name such as
    ``Class.lvclass:Method.vi``); a VI reference given as ``vi_path`` is
    returned as it is. ``options`` are Open VI Reference's option flags."""
    function = vi_path if callable(vi_path) else _vi_function(registry, vi_path)
    if options & OPTION_CALL_AND_COLLECT:
        with _lock:
            _collecting.add(function)
    return function


def _event_loop() -> asyncio.AbstractEventLoop:
    """The event loop asynchronous calls run on, started on first use."""
    global _loop
    with _lock:
        if _loop is None:
            _loop = asyncio.new_event_loop()
            threading.Thread(
                target=_loop.run_forever, name="lvkit-vi-server", daemon=True
            ).start()
        return _loop


def _keywords(
    registry: ModuleType, reference: Callable[..., Any], arguments: dict[int, Any]
) -> tuple[dict[str, Any], tuple[int, ...]]:
    """``reference``'s keyword arguments for ``arguments`` (value by connector-pane
    index), and the connector-pane index of each item it returns."""
    package = registry.__package__
    module = reference.__module__
    if package and module.startswith(f"{package}."):
        module = module[len(package) + 1 :]
    layout = registry.LAYOUTS.get((module, reference.__name__))
    if layout is None:
        raise LookupError(
            f"the connector pane of {reference.__name__!r} is not known: "
            "it was not generated with its connector pane"
        )
    inputs, outputs = layout
    names = list(inspect.signature(reference).parameters)
    unknown = sorted(set(arguments) - set(inputs))
    if unknown:
        raise LookupError(
            f"{reference.__name__!r} has no input at connector pane index {unknown[0]}"
        )
    return (
        {
            names[i]: arguments[index]
            for i, index in enumerate(inputs)
            if index in arguments
        },
        outputs,
    )


def _by_index(outputs: tuple[int, ...], result: Any) -> dict[int, Any]:
    """What a VI returned, by connector-pane index."""
    return {} if result is None else dict(zip(outputs, result))


def call_by_reference(
    registry: ModuleType, reference: Callable[..., Any], arguments: dict[int, Any]
) -> dict[int, Any]:
    """Call ``reference`` with ``arguments`` (a value for each wired input, by
    connector-pane index) and return what it returned, by connector-pane index."""
    keywords, outputs = _keywords(registry, reference, arguments)
    return _by_index(outputs, reference(**keywords))


def start_async_call(
    registry: ModuleType, reference: Callable[..., Any], arguments: dict[int, Any]
) -> None:
    """Start calling ``reference`` with ``arguments`` and return without waiting."""
    keywords, outputs = _keywords(registry, reference, arguments)
    call = asyncio.run_coroutine_threadsafe(
        asyncio.to_thread(reference, **keywords), _event_loop()
    )
    with _lock:
        if reference not in _collecting:
            return
        pending = _started.setdefault(reference, queue.Queue())
    pending.put((call, outputs))


def wait_on_async_call(reference: Callable[..., Any]) -> dict[int, Any]:
    """Wait for a call started on ``reference`` and return what the VI returned,
    by connector-pane index. Calls started on one reference are collected in the
    order they started. An error in the called VI is raised."""
    with _lock:
        pending = _started.setdefault(reference, queue.Queue())
    call, outputs = pending.get()
    return _by_index(outputs, call.result())
