"""The lvnet text of the values that are objects: an error cluster and a class
object (lvnet §4, "Value text").

An error cluster is the plain cluster of its three fields, so a warning (status
False, code non-zero) and an error read differently. A class object is its class
name followed by its fields in parentheses; the file holds no private data for a
constant, so the fields are empty (``TestResult.lvclass()``).
"""

from __future__ import annotations

import ast

from ..models import LVType, ScalarValue


def error_cluster_text(value: object) -> str:
    """``{'status': False, 'code': 0, 'source': ''}``: the error cluster a constant
    holds, or the value's own text when it is not a cluster of those fields."""
    data = value
    if isinstance(value, str):
        try:
            data = ast.literal_eval(value)
        except (ValueError, SyntaxError):
            return value
    if not isinstance(data, dict):
        return str(value)
    return str(
        {
            "status": bool(data.get("status", False)),
            "code": data.get("code", 0),
            "source": data.get("source", ""),
        }
    )


def is_class_object_type(lv_type: LVType | None) -> bool:
    """Whether a value of this type is a class object."""
    return (
        lv_type is not None
        and lv_type.underlying_type == "Refnum"
        and bool(lv_type.classname)
    )


def class_object_text(value: ScalarValue, lv_type: LVType) -> str:
    """``TestResult.lvclass()``: the class named by the value (or by the type when
    the value names none), followed by its fields."""
    name = value if isinstance(value, str) and value else lv_type.type_descriptor()
    if len(name) > 1 and name[0] == name[-1] == '"':
        name = name[1:-1]
    return f"{name}()"
