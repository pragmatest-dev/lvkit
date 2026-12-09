"""The right-click options a function stores in its own ``objFlags``.

``data/function_options.json`` lists, for a primitive id, each option: the bit it
is, the lvnet setting word, NI's menu word, the value of a newly placed node and
the NI page that names it. A set bit is the option on, whatever its default. A bit
no option here names is not decoded.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache

from ._data import data_dir


@dataclass(frozen=True)
class FunctionOption:
    """One option: ``setting`` is the word lvnet and JSON write, ``ni_name`` NI's
    menu word, ``default`` the value of a newly placed node."""

    bit: int
    setting: str
    ni_name: str
    default: bool
    doc_url: str


@lru_cache(maxsize=1)
def _table() -> dict[int, tuple[FunctionOption, ...]]:
    path = data_dir() / "function_options.json"
    raw = json.loads(path.read_text(encoding="utf-8"))["options"]
    return {
        int(prim_id): tuple(FunctionOption(**entry) for entry in entries)
        for prim_id, entries in raw.items()
    }


def function_options(prim_id: int | None) -> tuple[FunctionOption, ...]:
    """The options of the function ``prim_id`` (empty when it has none)."""
    return _table().get(prim_id, ()) if prim_id is not None else ()


def decode_options(prim_id: int | None, obj_flags: int) -> dict[str, bool]:
    """Each option of the function ``prim_id`` by setting word, as ``obj_flags``
    states it."""
    return {
        option.setting: bool(obj_flags & option.bit)
        for option in function_options(prim_id)
    }


def decode_options_by_name(prim_id: int | None, obj_flags: int) -> dict[str, bool]:
    """Each option of the function ``prim_id`` by NI's menu word, as ``obj_flags``
    states it."""
    return {
        option.ni_name: bool(obj_flags & option.bit)
        for option in function_options(prim_id)
    }


def option_is_on(prim_id: int | None, obj_flags: int, setting: str) -> bool:
    """Whether the option ``setting`` of the function ``prim_id`` is on in
    ``obj_flags``; a function without that option has it off."""
    return decode_options(prim_id, obj_flags).get(setting, False)


def option_field(setting: str) -> str:
    """The settings field that carries the option word ``setting``."""
    return setting.replace("-", "_")


@lru_cache(maxsize=1)
def _names_by_setting() -> dict[str, str]:
    return {
        option.setting: option.ni_name
        for options in _table().values()
        for option in options
    }


def option_name(setting: str) -> str:
    """NI's menu word of the option the setting word ``setting`` names."""
    return _names_by_setting()[setting]


def option_setting(ni_name: str) -> str:
    """The setting word of the option NI's menu word ``ni_name`` names."""
    return next(s for s, n in _names_by_setting().items() if n == ni_name)


def all_option_settings() -> tuple[str, ...]:
    """Every option word any function has, sorted."""
    return tuple(sorted({o.setting for options in _table().values() for o in options}))
