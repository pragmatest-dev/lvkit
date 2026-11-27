"""A malleable VI (``.vim``) adapts to type at its connector pane: a call of one
passes each value as it is, with no ``Variant`` made at its interface, while a call
of a plain VI whose control is a Variant still receives a ``Variant``. Tiny handmade
projects, generated and executed."""

from __future__ import annotations

from tests.error_diagrams import (
    I32,
    REQUIRED,
    Project,
    Vi,
    project,  # noqa: F401  (the fixture)
)

_VARIANT_TYPE = '<TypeDesc Type="Variant" Format="inline" />'


def _passthrough(name: str) -> Vi:
    vi = Vi(name)
    variant_type = vi.add_type(_VARIANT_TYPE)
    variant = vi.control("variant", variant_type, REQUIRED)
    vi.wire(variant, vi.indicator("table", variant_type))
    return vi


def _caller(callee: str) -> Vi:
    vi = Vi("Caller.vi")
    variant_type = vi.add_type(_VARIANT_TYPE)
    call = vi.subvi(callee, variant=(0, I32, False), table=(1, variant_type, True))
    vi.wire(vi.control("x", I32, REQUIRED), call["variant"])
    vi.wire(call["table"], vi.indicator("table", variant_type))
    return vi


def test_a_call_of_a_malleable_vi_passes_the_value_as_it_is(
    project: Project,  # noqa: F811
) -> None:
    project.add(_passthrough("Pass.vim"))
    project.add(_caller("Pass.vim"))
    package = project.generate("Caller.vi")
    assert package.function(5).table == 5


def test_a_call_of_a_plain_vi_still_makes_a_variant(
    project: Project,  # noqa: F811
) -> None:
    project.add(_passthrough("Pass.vi"))
    project.add(_caller("Pass.vi"))
    package = project.generate("Caller.vi")
    assert package.function(5).table == package.variants.Variant(
        5, package.variants.LV_I32
    )
