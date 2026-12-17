"""Tiny block diagrams whose versions differ only in a wire on a structure's
border: a Case Structure's frames drive one output tunnel, a loop's count, stop
condition and output tunnel are each fed from a chosen constant, and a node
sits bare in the root diagram or inside a new structure."""

from __future__ import annotations

from tests.case_structure_fixture import FrameSpec, _selector_xml
from tests.structure_diagrams import (
    BOOL,
    I32,
    constant,
    dco,
    diag,
    face,
    frame_diagram,
    increment,
    loop,
    one_input_primitive,
    root_diagram,
    srn,
    term,
    tunnel,
    wire,
)

READER = 810  # Increment_810 reads the structure's output tunnel
CASE = 600
CASE_FRAMES = [FrameSpec(ranges=((0, 0),)), FrameSpec(ranges=((1, 1),))]

# What drives a frame's output tunnel: the frame's own Increment or Decrement of
# the input tunnel, the input tunnel's face itself, or nothing (Use Default If
# Unwired).
INC, DEC, INPUT = "inc", "dec", "input"

# Two producers of a number and two of a Boolean in the root diagram, so a test
# can move a wire from one to the other: the outputs of Increment_40,
# Decrement_50, Not_60 and Not_70.
NUMBER_A, NUMBER_B, FLAG_A, FLAG_B = 41, 51, 61, 71
DECREMENT, NOT = 1058, 1064


def _root() -> tuple[list[str], str, list[str]]:
    """The root's producers (structures list), the constants' ``sRN`` (node
    list) and the wires feeding the producers."""
    producers = [
        increment(40),
        one_input_primitive(50, DECREMENT),
        one_input_primitive(60, NOT, BOOL),
        one_input_primitive(70, NOT, BOOL),
    ]
    constants = srn(
        800,
        [
            constant(701, I32, 7),
            constant(702, I32, 8),
            constant(705, BOOL, False),
            constant(706, BOOL, True),
        ],
    )
    wires = [wire(801, 701, 43), wire(802, 702, 53), wire(803, 705, 63)]
    return producers, constants, [*wires, wire(804, 706, 73)]


def _root_with(structures: list[str], wires: list[str]) -> str:
    producers, constants, producer_wires = _root()
    return root_diagram(
        [*structures, increment(READER), *producers],
        [constants],
        [*wires, *producer_wires],
    )


def case_xml(
    out0: str | None = INC,
    out1: str | None = INC,
    *,
    selector_from: int = NUMBER_A,
    input_from: int = NUMBER_B,
    case_uid: int = CASE,
    rekey_output: bool = False,
) -> str:
    """An integer Case Structure with an input tunnel (fed from the producer
    terminal ``input_from``) and an output tunnel read by Increment_810. Frame 0
    and frame 1 each hold an Increment and a Decrement of the input tunnel and the
    output tunnel's face; ``out0`` / ``out1`` say what drives that face. The
    selector is fed from ``selector_from``. ``rekey_output`` gives the output
    tunnel's terminals new uids, as LabVIEW does when it saves the VI again."""
    c = case_uid
    o = c + (500 if rekey_output else 0)  # the output tunnel's uid base
    selector = dco("caseSel", c + 2, type_id=I32, faces=[c + 11, c + 12, c + 1])
    border = (
        term(c + 1, selector)
        + tunnel("csTun", c + 20, c + 21, [c + 22, c + 23])
        + tunnel("csTun", o + 30, o + 31, [o + 32, o + 33], output=True)
    )
    wires = [
        wire(901, input_from, c + 20),
        wire(902, selector_from, c + 1),
        wire(903, o + 30, READER + 3),
    ]
    frames = ""
    for i, source in enumerate((out0, out1)):
        base = c + 100 * (i + 1)
        inc, dec = base + 10, base + 20
        faces = [
            face(c + 11 + i, c + 2),
            face(c + 22 + i, c + 21),
            face(o + 32 + i, o + 31),
        ]
        frames += diag(
            base,
            nodes=[
                srn(base + 1, faces),
                f'<SL__arrayElement uid="{inc}" />',
                f'<SL__arrayElement uid="{dec}" />',
            ],
            structures=[increment(inc), one_input_primitive(dec, DECREMENT)],
        )
        wires += [
            wire(910 + i, c + 22 + i, inc + 3),
            wire(912 + i, c + 22 + i, dec + 3),
        ]
        sources = {INC: inc + 1, DEC: dec + 1, INPUT: c + 22 + i}
        if source is not None:
            wires.append(wire(920 + i, sources[source], o + 32 + i))
    case = (
        f'<SL__arrayElement class="caseStruct" uid="{c}">'
        f'<termList elements="3">{border}</termList>'
        f'<diagramList elements="2">{frames}</diagramList>'
        f"{_selector_xml('integer', CASE_FRAMES, True)}</SL__arrayElement>"
    )
    return _root_with([case], wires)


def two_tunnel_case_xml(*, swapped: bool = False, crossed: bool = False) -> str:
    """An integer Case Structure with two input tunnels, both fed from the one
    producer terminal ``NUMBER_A``. In each frame an Increment reads one tunnel's
    face and a Decrement the other's. ``swapped`` is the same diagram saved again:
    both tunnels have new uids and the one listed first feeds the Decrement.
    ``crossed`` keeps the uids but has the Increment and the Decrement read the
    other tunnel."""
    c = CASE
    shift = 500 if swapped else 0
    first, second = c + 20 + shift, c + 40 + shift
    reads_inc, reads_dec = (second, first) if swapped or crossed else (first, second)
    selector = dco("caseSel", c + 2, type_id=I32, faces=[c + 11, c + 12, c + 1])
    border = (
        term(c + 1, selector)
        + tunnel("csTun", first, first + 1, [first + 2, first + 3])
        + tunnel("csTun", second, second + 1, [second + 2, second + 3])
    )
    wires = [
        wire(901, NUMBER_A, first),
        wire(902, NUMBER_A, c + 1),
        wire(903, NUMBER_A, second),
    ]
    frames = ""
    for i in range(2):
        base = c + 100 * (i + 1)
        inc, dec = base + 10, base + 20
        faces = [
            face(c + 11 + i, c + 2),
            face(first + 2 + i, first + 1),
            face(second + 2 + i, second + 1),
        ]
        frames += diag(
            base,
            nodes=[
                srn(base + 1, faces),
                f'<SL__arrayElement uid="{inc}" />',
                f'<SL__arrayElement uid="{dec}" />',
            ],
            structures=[increment(inc), one_input_primitive(dec, DECREMENT)],
        )
        wires += [
            wire(910 + i, reads_inc + 2 + i, inc + 3),
            wire(912 + i, reads_dec + 2 + i, dec + 3),
        ]
    case = (
        f'<SL__arrayElement class="caseStruct" uid="{c}">'
        f'<termList elements="3">{border}</termList>'
        f'<diagramList elements="2">{frames}</diagramList>'
        f"{_selector_xml('integer', CASE_FRAMES, True)}</SL__arrayElement>"
    )
    return _root_with([case], wires)


LOOP = 400
ITERATION = LOOP + 90002  # the loop's iteration terminal ``i`` (structure_diagrams)


def loop_xml(
    kind: str,
    out_from: str = INC,
    control_from: int | None = None,
    *,
    output_class: str = "lpTun",
) -> str:
    """A For Loop (count N fed from ``control_from``, default ``NUMBER_A``) or a
    While Loop (stop condition fed from ``control_from``, default ``FLAG_A``) whose
    output tunnel Increment_810 reads. The tunnel's face is driven by the body's
    Increment of ``i`` (``INC``) or by ``i`` itself (``INPUT``)."""
    body_faces = [face(412, 411), face(422, 421)]
    border = [
        tunnel("lMax" if kind == "forLoop" else "lpTun", 410, 411, [412]),
        tunnel(output_class, 420, 421, [422], output=True),
    ]
    extra = ""
    wires = [wire(903, 420, READER + 3), wire(910, ITERATION, 23)]
    if kind == "forLoop":
        wires.append(wire(901, control_from or NUMBER_A, 410))
    else:
        border = border[1:]
        body_faces = body_faces[1:]
        body_faces.append(term(431, '<dco uid="430"/>'))
        extra = (
            '<loopTestDCO class="lTst" uid="430"><objFlags>65536</objFlags>'
            '<termList elements="1"><SL__arrayElement uid="431"/></termList>'
            "</loopTestDCO>"
        )
        wires.append(wire(901, control_from or FLAG_A, 431))
    wires.append(wire(920, 21 if out_from == INC else ITERATION, 422))
    body = diag(
        450,
        nodes=[srn(460, body_faces), '<SL__arrayElement uid="20" />'],
        structures=[increment(20)],
    )
    return _root_with([loop(kind, LOOP, border, body, extra)], wires)


def bare_xml() -> str:
    """Increment_40 -> Increment_20 -> Increment_810, no structure."""
    return _root_with(
        [increment(20)], [wire(901, NUMBER_A, 23), wire(902, 21, READER + 3)]
    )


def wrapped_case_xml() -> str:
    """``bare_xml`` with Increment_20 inside frame 1 of a new Case Structure
    (frame 0 is empty); the wires pass through an input and an output tunnel."""
    c = 500
    selector = dco("caseSel", c + 2, type_id=I32, faces=[c + 11, c + 12, c + 1])
    border = (
        term(c + 1, selector)
        + tunnel("csTun", c + 20, c + 21, [c + 22, c + 23])
        + tunnel("csTun", c + 30, c + 31, [c + 32, c + 33], output=True)
    )
    empty = frame_diagram(
        c + 100,
        c + 101,
        [face(c + 11, c + 2), face(c + 22, c + 21), face(c + 32, c + 31)],
    )
    inner = diag(
        c + 200,
        nodes=[
            srn(
                c + 201,
                [face(c + 12, c + 2), face(c + 23, c + 21), face(c + 33, c + 31)],
            ),
            '<SL__arrayElement uid="20" />',
        ],
        structures=[increment(20)],
    )
    case = (
        f'<SL__arrayElement class="caseStruct" uid="{c}">'
        f'<termList elements="3">{border}</termList>'
        f'<diagramList elements="2">{empty}{inner}</diagramList>'
        f"{_selector_xml('integer', CASE_FRAMES, True)}</SL__arrayElement>"
    )
    return _root_with(
        [case],
        [
            wire(901, NUMBER_A, c + 20),
            wire(902, NUMBER_B, c + 1),
            wire(903, c + 23, 23),
            wire(904, 21, c + 33),
            wire(905, c + 30, READER + 3),
        ],
    )


def wrapped_loop_xml() -> str:
    """``bare_xml`` with Increment_20 inside a new For Loop (count from
    Decrement_50)."""
    border = [
        tunnel("lMax", 410, 411, [412]),
        tunnel("lpTun", 430, 431, [432]),
        tunnel("lpTun", 420, 421, [422], output=True),
    ]
    body = diag(
        450,
        nodes=[
            srn(460, [face(412, 411), face(432, 431), face(422, 421)]),
            '<SL__arrayElement uid="20" />',
        ],
        structures=[increment(20)],
    )
    return _root_with(
        [loop("forLoop", LOOP, border, body)],
        [
            wire(901, NUMBER_B, 410),
            wire(902, NUMBER_A, 430),
            wire(903, 432, 23),
            wire(904, 21, 422),
            wire(905, 420, READER + 3),
        ],
    )


def conditional_loop_xml(condition_from: int = 81) -> str:
    """A For Loop (count from ``NUMBER_A``) whose output tunnel is Conditional;
    the condition terminal is fed from the output of Not_80 or Not_90, both inside
    the body, which drives the tunnel's face from the iteration terminal."""
    conditional = term(
        420,
        dco(
            "lpTun",
            421,
            type_id=I32,
            faces=[422, 420],
            flags=1,
            extra='<IsConditional>True</IsConditional><LpTunConditionDCO uid="440" />',
        ),
    )
    condition = term(
        442,
        '<dco class="lpTunConditionDCO" uid="440"><termList elements="2">'
        '<SL__arrayElement uid="441" /><SL__arrayElement uid="442" /></termList>'
        '<lpTunDCO uid="421" /></dco>',
    )
    border = [tunnel("lMax", 410, 411, [412]), conditional, condition]
    body = diag(
        450,
        nodes=[
            srn(460, [face(412, 411), face(422, 421), face(441, 440)]),
            '<SL__arrayElement uid="80" />',
            '<SL__arrayElement uid="90" />',
        ],
        structures=[
            one_input_primitive(80, NOT, BOOL),
            one_input_primitive(90, NOT, BOOL),
        ],
    )
    return _root_with(
        [loop("forLoop", LOOP, border, body)],
        [
            wire(901, NUMBER_A, 410),
            wire(902, condition_from, 441),
            wire(903, ITERATION, 422),
            wire(904, 420, READER + 3),
        ],
    )


def register_loop_xml(register: bool) -> str:
    """A For Loop (count from ``NUMBER_B``) whose Increment_20 reads the value
    from ``NUMBER_A`` on input terminal 430 and drives output terminal 420, which
    Increment_810 reads. The terminals are a shift register's two sides when
    ``register`` is set, else a plain input and output tunnel; every wire is the
    same."""
    left, right = ("lSR", "rSR") if register else ("lpTun", "lpTun")
    border = [
        tunnel("lMax", 410, 411, [412]),
        tunnel(left, 430, 431, [432]),
        tunnel(right, 420, 421, [422], output=True),
    ]
    body = diag(
        450,
        nodes=[
            srn(460, [face(412, 411), face(432, 431), face(422, 421)]),
            '<SL__arrayElement uid="20" />',
        ],
        structures=[increment(20)],
    )
    return _root_with(
        [loop("forLoop", LOOP, border, body)],
        [
            wire(901, NUMBER_B, 410),
            wire(902, NUMBER_A, 430),
            wire(903, 432, 23),
            wire(904, 21, 422),
            wire(905, 420, READER + 3),
        ],
    )
