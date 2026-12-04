"""A Bundle/Unbundle By Name node is named by the direction of its field
terminals: an Unbundle By Name when they are outputs, a Bundle By Name when they
are inputs, the same in lvnet, describe and JSON. Each test builds a tiny
diagram."""

from __future__ import annotations

from tests.error_diagrams import (
    Project,
    Vi,
    bundle,
    json_body,
    project,  # noqa: F401  (the fixture)
    unbundle,
)

NAME = "NMuxName.vi"


def test_an_nmux_unbundling_a_field_is_an_unbundle_by_name(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi(NAME)
    ein = vi.error_in()
    code = vi.indicator("code", 1)
    ids = unbundle(vi, [("code", 1)])
    vi.wire(ein, ids["cluster"])
    vi.wire(ids["code"], code)
    project.add(vi)
    views = project.views(NAME)
    assert "function 'Unbundle By Name'#" in views.lvnet
    assert "function 'Unbundle By Name'#" in views.terse
    assert "Bundle/Unbundle By Name" not in views.lvnet
    assert "Unbundle By Name" in views.describe
    assert "Bundle/Unbundle By Name" not in views.describe
    assert '"name":"Unbundle By Name"' in json_body(views)


def test_an_nmux_bundling_a_field_is_a_bundle_by_name(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi(NAME)
    ein = vi.error_in()
    eout = vi.error_out()
    ids = bundle(vi, [("code", 1)])
    vi.wire(ein, ids["cluster in"])
    vi.wire(vi.int_constant(3), ids["code"])
    vi.wire(ids["cluster out"], eout)
    project.add(vi)
    views = project.views(NAME)
    assert "function 'Bundle By Name'#" in views.lvnet
    assert "function 'Bundle By Name'#" in views.terse
    assert "Bundle/Unbundle By Name" not in views.lvnet
    assert "Bundle By Name" in views.describe
    assert '"name":"Bundle By Name"' in json_body(views)
