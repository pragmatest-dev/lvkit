"""A constant whose Python value is ``None`` (No Error, Not a Path) wired to a
terminal is a value: it is written, never read as nothing wired, which would give
the terminal its type's default or keep what it held."""

from __future__ import annotations

import pytest

from tests.case_structure_fixture import FrameSpec
from tests.error_construct_diagrams import NAME
from tests.error_diagrams import BOOL, ERR, PATH, REQUIRED, Project, Vi
from tests.structure_diagrams import path_bytes
from tests.test_errors_as_values import project  # noqa: F401

NOT_A_PATH = path_bytes(2, []).hex()
FRAMES = [FrameSpec(ranges=((0, 0),)), FrameSpec(ranges=((1, 1),))]


def test_no_error_is_written_to_a_local_variable(project: Project) -> None:  # noqa: F811
    """The local of the error in is set to no error, then read to the error out."""
    vi = Vi(NAME)
    ein = vi.error_in()
    eout = vi.error_out()
    write, read = vi.local_variable(ein), vi.local_variable(ein)
    vi.wire(vi.error_constant("none"), write)
    vi.wire(read, eout)
    project.add(vi)
    package = project.generate(NAME)
    assert package.function(error_in=package.error(9)).error_out is None


def test_no_error_is_written_to_an_indicator_in_a_frame(project: Project) -> None:  # noqa: F811
    """A Local Variable writes the error in to ``saved``, then the True frame, where
    its terminal is, writes no error."""
    vi = Vi(NAME)
    flag = vi.control("flag", BOOL, REQUIRED)
    ein = vi.error_in()
    saved = vi.indicator("saved", ERR)
    vi.wire(ein, vi.local_variable(saved))
    case = vi.case("boolean", BOOL, FRAMES, default_frame=None)
    vi.wire(flag, case.selector)
    with vi.inside(case.scopes[1]):
        none = vi.error_constant("none")
    vi.place_inside(saved, case.scopes[1])
    vi.wire(none, saved)
    project.add(vi)
    package = project.generate(NAME)
    error = package.error(9)
    assert package.function(flag=True, error_in=error).saved is None
    assert package.function(flag=False, error_in=error).saved is error


def _path_out(project: Project, structure: str) -> str:  # noqa: F811
    """Not a Path goes out of ``structure`` by a tunnel to the indicator ``out``."""
    vi = Vi(NAME)
    out = vi.indicator("out", PATH)
    if structure == "loop":
        made = vi.loop("forLoop", tunnels=[(PATH, True)])
        vi.wire(vi.int_constant(2), made.selector)
    elif structure == "case":
        flag = vi.control("flag", BOOL, REQUIRED)
        made = vi.case(
            "boolean", BOOL, FRAMES, default_frame=None, tunnels=[(PATH, True)]
        )
        vi.wire(flag, made.selector)
    else:
        made = vi.disable(2, tunnels=[(PATH, True)])
    (tunnel,) = made.tunnels
    for scope, face in zip(made.scopes, tunnel.faces, strict=True):
        with vi.inside(scope):
            constant = vi.constant(PATH, NOT_A_PATH)
        vi.wire(constant, face)
    vi.wire(tunnel.outer, out)
    project.add(vi)
    return NAME


@pytest.mark.parametrize(
    ("structure", "inputs"),
    [
        ("loop", {}),
        ("case", {"flag": True}),
        ("case", {"flag": False}),
        ("disable", {}),
    ],
)
def test_not_a_path_goes_out_of_a_structure(
    project: Project,  # noqa: F811
    structure: str,
    inputs: dict[str, bool],
) -> None:
    package = project.generate(_path_out(project, structure))
    assert package.function(**inputs).out is None


def test_one_frame_sends_not_a_path(project: Project) -> None:  # noqa: F811
    """The True frame sends Not a Path, the False frame the control ``p``."""
    vi = Vi(NAME)
    flag = vi.control("flag", BOOL, REQUIRED)
    p = vi.control("p", PATH, REQUIRED)
    out = vi.indicator("out", PATH)
    case = vi.case(
        "boolean",
        BOOL,
        FRAMES,
        default_frame=None,
        tunnels=[(PATH, False), (PATH, True)],
    )
    p_in, sent = case.tunnels
    vi.wire(flag, case.selector)
    vi.wire(p, p_in.outer)
    vi.wire(p_in.faces[0], sent.faces[0])
    with vi.inside(case.scopes[1]):
        constant = vi.constant(PATH, NOT_A_PATH)
    vi.wire(constant, sent.faces[1])
    vi.wire(sent.outer, out)
    project.add(vi)
    package = project.generate(NAME)
    assert package.function(flag=True, p="a").out is None
    assert package.function(flag=False, p="a").out == "a"
