"""``LabVIEWObject``, the root of every LabVIEW class hierarchy, and the functions
that act on a class hierarchy."""

from __future__ import annotations


class LabVIEWObject:
    """The class every LabVIEW class descends from."""


def preserve_run_time_class(target: object, obj: object) -> object:
    """NI's Preserve Run-Time Class: "checks at run time whether object in is of
    the same class as, or is a child class of, target object". The result is
    ``obj``; one that is not of the target's class is an error."""
    if isinstance(target, LabVIEWObject) and not isinstance(obj, type(target)):
        raise TypeError(
            f"{type(obj).__name__} is not {type(target).__name__} or a child class"
        )
    return obj
