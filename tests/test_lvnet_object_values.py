"""An error cluster and a class object are written as values of their own type
(lvnet §10.3): the plain cluster of its three fields, and the class
name followed by its fields."""

from __future__ import annotations

from lvkit.graph.lvnet_object_values import (
    class_object_text,
    error_cluster_text,
    is_class_object_type,
)
from lvkit.graph.lvnet_value_write import value_text
from lvkit.graph.models import Constant
from lvkit.graph.netlist_value import constant_model_value
from lvkit.graph.op_walk import _const_value_str
from lvkit.models import LVType, LVTypeKind

from .test_lvnet_roundtrip import error_cluster_type


def _written(const: Constant) -> str:
    return value_text(constant_model_value(const), const.lv_type)


def _class_type(name: str) -> LVType:
    return LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum", classname=name)


def test_an_error_cluster_keeps_its_status_and_code() -> None:
    assert error_cluster_text({"status": False, "code": 0, "source": ""}) == (
        "{'status': False, 'code': 0, 'source': ''}"
    )
    # A warning has a code and no status; an error has both.
    assert error_cluster_text("{'status': False, 'code': 5, 'source': 'x'}") == (
        "{'status': False, 'code': 5, 'source': 'x'}"
    )
    assert error_cluster_text({"status": True, "code": 5}) == (
        "{'status': True, 'code': 5, 'source': ''}"
    )


def test_a_class_object_is_its_class_name_and_fields() -> None:
    lv_type = _class_type("TestResult.lvclass")
    assert is_class_object_type(lv_type)
    assert class_object_text("TestResult.lvclass", lv_type) == "TestResult.lvclass()"
    const = Constant(id="vi::1", value="TestResult.lvclass", lv_type=lv_type)
    assert _written(const) == "Class{'TestResult.lvclass'}()"
    assert _const_value_str(const) == "TestResult.lvclass()"


def test_the_neighbours_are_not_class_objects() -> None:
    assert not is_class_object_type(LVType(kind=LVTypeKind.PRIMITIVE))
    assert not is_class_object_type(error_cluster_type())
