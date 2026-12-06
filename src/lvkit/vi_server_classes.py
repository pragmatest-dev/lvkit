"""The VI Server class a generic reference (``RefType="LVObjCtl"``) is of.

A VI file stores the class as a number, ``CtlFlags``. Every reader of that number
goes through ``class_of`` (``labview-binary-format.md``, "A generic VI Server
reference names its class in CtlFlags"). The rule, in order:

1. 1 is Application and 2 is VI (``vi_server_classes.json``);
2. 3 to 56 are the class NI's Class ID table names (``control_classes.json``);
3. any other number in ``vi_server_classes.json`` is the class in NI's VI Server
   Class Hierarchy that the stored node class names of that number equal exactly;
4. a number in no row names no class: the number is kept (``class_number``), never
   expanded by guess.
"""

from __future__ import annotations

import functools
import json

from ._data import data_dir
from .control_classes import class_ids

_PATH = data_dir() / "vi_server_classes.json"


@functools.cache
def _names() -> dict[int, str]:
    with open(_PATH, encoding="utf-8") as handle:
        raw = json.load(handle)
    names = {number: name for name, number in class_ids().items()}
    for code, row in raw["classes"].items():
        number = int(code, 16)
        if number in names:
            raise ValueError(f"{_PATH.name}: {code} is also in NI's Class ID table")
        names[number] = row["class"]
    return names


def class_number(ctl_flags: str | None) -> int | None:
    """The class number a reference's stored ``CtlFlags`` holds; None when the type
    stores no ``CtlFlags``."""
    if not ctl_flags:
        return None
    return int(ctl_flags, 16)


def class_of(ctl_flags: str | None) -> str | None:
    """The VI Server class a reference's stored ``CtlFlags`` names: the class name,
    or None when no row names the number or the type stores no ``CtlFlags``."""
    number = class_number(ctl_flags)
    return None if number is None else _names().get(number)
