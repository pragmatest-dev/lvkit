"""Code generation for the collection, data, flatten and text-file primitives.

Each primitive is a one-node VI (``tests/prim_vi.py``) generated and executed;
the node's whole terminal list is asserted against its catalog entry, and its
name against what ``describe`` prints for a hand-written block diagram.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.describe import describe_vi
from lvkit.models import ClusterField, LVType, LVTypeKind
from lvkit.primitive_resolver import get_resolver
from lvkit.runtime import file_ops, lv
from lvkit.runtime.labview_object import LabVIEWObject, preserve_run_time_class
from tests.prim_vi import Pin, array_of, generate_one, scalar

BOOL = scalar("Boolean")
STR = scalar("String")
I32 = scalar("NumInt32")
I64 = scalar("NumInt64")


def collection(kind: str, element: LVType, value: LVType | None = None) -> LVType:
    return LVType(
        kind=LVTypeKind.PRIMITIVE,
        underlying_type=kind,
        element_type=element,
        value_type=value,
    )


SET_OF_STR = collection("Set", STR)
MAP_STR_I32 = collection("Map", STR, I32)

# (primResID, name, [(index, direction, name)]) -- the whole pane of each entry.
PANES = [
    (2451, "Empty Collection?", [(0, "out", "empty"), (1, "in", "collection")]),
    (
        2452,
        "Insert Into Set",
        [
            (2, "out", "already_included"),
            (3, "out", "set_out"),
            (10, "in", "element"),
            (11, "in", "set_in"),
        ],
    ),
    (
        2453,
        "Remove From Set",
        [
            (2, "out", "not_included"),
            (3, "out", "set_out"),
            (10, "in", "element"),
            (11, "in", "set_in"),
        ],
    ),
    (
        2458,
        "Look In Map",
        [
            (1, "out", "value"),
            (2, "out", "key_not_found"),
            (9, "in", "default_value"),
            (10, "in", "key"),
            (11, "in", "map"),
        ],
    ),
    (
        2409,
        "Delete Data Value Reference",
        [
            (0, "out", "error_out"),
            (3, "out", "data_value"),
            (4, "in", "error_in"),
            (7, "in", "data_value_reference"),
        ],
    ),
    (
        2401,
        "Swap Values",
        [
            (1, "out", "y_prime"),
            (3, "out", "x_prime"),
            (12, "in", "y"),
            (13, "in", "swap"),
            (14, "in", "x"),
        ],
    ),
    (1169, "Cluster To Array", [(0, "out", "array"), (1, "in", "cluster")]),
    (1155, "To Quad Integer", [(0, "out", "quad_integer"), (1, "in", "number")]),
    (1435, "Temporary Directory", [(0, "out", "path")]),
    (1610, "Request Deallocation", [(0, "in", "flag")]),
    (
        8018,
        "Preserve Run-Time Class",
        [
            (0, "out", "object_out"),
            (1, "out", "error_out"),
            (2, "in", "target_object"),
            (3, "in", "object_in"),
            (4, "in", "error_in"),
        ],
    ),
    (
        1164,
        "Flatten To String",
        [
            (0, "out", "error_out"),
            (2, "out", "type_string"),
            (3, "out", "data_string"),
            (8, "in", "error_in"),
            (9, "in", "byte_order"),
            (10, "in", "prepend_size"),
            (11, "in", "anything"),
        ],
    ),
    (
        9112,
        "Preview Queue Element",
        [
            (0, "in", "queue"),
            (2, "in", "timeout_ms"),
            (3, "in", "error_in"),
            (8, "out", "queue_out"),
            (9, "out", "element"),
            (10, "out", "timed_out"),
            (11, "out", "error_out"),
        ],
    ),
    (
        8080,
        "Write to Text File",
        [
            (0, "out", "error_out"),
            (1, "out", "cancelled"),
            (3, "out", "refnum_out"),
            (7, "in", "prompt"),
            (8, "in", "error_in"),
            (10, "in", "text"),
            (11, "in", "file"),
        ],
    ),
]


@pytest.mark.parametrize("prim_id,name,pane", PANES, ids=[p[1] for p in PANES])
def test_catalog_pane(prim_id, name, pane):
    entry = get_resolver().resolve(prim_id=prim_id)
    assert entry is not None and entry.name == name
    assert [(t.index, t.direction, t.name) for t in entry.terminals] == pane


def _bd_xml(prim_id: int, pane) -> str:
    terms = "".join(
        f'<SL__arrayElement class="term" uid="{100 + i}"><dco class="parm" '
        f'uid="{200 + i}"><parmIndex>{index}</parmIndex></dco></SL__arrayElement>'
        for i, (index, _direction, _name) in enumerate(pane)
    )
    return (
        "<?xml version='1.0' encoding='utf-8'?>"
        '<SL__rootObject class="oHExt" uid="1"><root class="diag" uid="2">'
        '<zPlaneList elements="0" /><nodeList elements="1">'
        f'<SL__arrayElement class="prim" uid="10"><primResID>{prim_id}</primResID>'
        f'<termList elements="{len(pane)}">{terms}</termList>'
        "</SL__arrayElement></nodeList></root></SL__rootObject>"
    )


@pytest.mark.parametrize("prim_id,name,pane", PANES, ids=[p[1] for p in PANES])
def test_describe_names_the_node(tmp_path: Path, prim_id, name, pane):
    bd_xml = tmp_path / "Prim_BDHb.xml"
    bd_xml.write_text(_bd_xml(prim_id, pane))
    graph = InMemoryVIGraph()
    graph.load_vi(bd_xml)
    text = describe_vi(graph, graph.list_vis()[0])
    assert text.endswith(f"## Operations\n{name} [prim {prim_id}]")


def _out(result, index: int):
    return getattr(result, f"output_{index}")


def test_empty_collection():
    generated = generate_one(
        2451,
        "Empty Collection?",
        [Pin(0, "output", BOOL), Pin(1, "input", SET_OF_STR)],
    )
    assert generated.run(set()) is True
    assert generated.run({"a"}) is False
    assert generated.run({}) is True
    assert generated.run({"k": 1}) is False


def test_insert_into_set_leaves_the_input_set_alone():
    generated = generate_one(
        2452,
        "Insert Into Set",
        [
            Pin(2, "output", BOOL),
            Pin(3, "output", SET_OF_STR),
            Pin(10, "input", STR),
            Pin(11, "input", SET_OF_STR),
        ],
    )
    original = {"a", "b"}
    result = generated.run("c", original)
    assert (_out(result, 2), _out(result, 3)) == (False, {"a", "b", "c"})
    assert original == {"a", "b"}
    again = generated.run("a", original)
    assert (_out(again, 2), _out(again, 3)) == (True, {"a", "b"})


def test_insert_into_set_with_the_flag_unwired():
    generated = generate_one(
        2452,
        "Insert Into Set",
        [
            Pin(2, "output", BOOL, wired=False),
            Pin(3, "output", SET_OF_STR),
            Pin(10, "input", STR),
            Pin(11, "input", SET_OF_STR),
        ],
    )
    assert generated.run("x", set()) == {"x"}


def test_remove_from_set():
    generated = generate_one(
        2453,
        "Remove From Set",
        [
            Pin(2, "output", BOOL),
            Pin(3, "output", SET_OF_STR),
            Pin(10, "input", STR),
            Pin(11, "input", SET_OF_STR),
        ],
    )
    original = {"a", "b"}
    result = generated.run("a", original)
    assert (_out(result, 2), _out(result, 3)) == (False, {"b"})
    assert original == {"a", "b"}
    missing = generated.run("z", original)
    assert (_out(missing, 2), _out(missing, 3)) == (True, {"a", "b"})


def test_look_in_map():
    generated = generate_one(
        2458,
        "Look In Map",
        [
            Pin(1, "output", I32),
            Pin(2, "output", BOOL),
            Pin(9, "input", I32),
            Pin(10, "input", STR),
            Pin(11, "input", MAP_STR_I32),
        ],
    )
    found = generated.run(-1, "a", {"a": 5})
    assert (_out(found, 1), _out(found, 2)) == (5, False)
    missing = generated.run(-1, "b", {"a": 5})
    assert (_out(missing, 1), _out(missing, 2)) == (-1, True)


def test_delete_data_value_reference_returns_the_data():
    reference = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum")
    generated = generate_one(
        2409,
        "Delete Data Value Reference",
        [
            Pin(3, "output", I32),
            Pin(4, "input", None, wired=False),
            Pin(7, "input", reference),
        ],
    )
    assert generated.run([41]) == 41


@pytest.mark.parametrize("swap,expected", [(True, (2, 1)), (False, (1, 2))])
def test_swap_values(swap, expected):
    generated = generate_one(
        2401,
        "Swap Values",
        [
            Pin(1, "output", I32),
            Pin(3, "output", I32),
            Pin(12, "input", I32),
            Pin(13, "input", BOOL),
            Pin(14, "input", I32),
        ],
    )
    # y = 1, x = 2: y' is x's data and x' is y's data when swapping.
    result = generated.run(1, swap, 2)
    assert (_out(result, 1), _out(result, 3)) == expected


def test_swap_values_swaps_when_the_flag_is_unwired():
    generated = generate_one(
        2401,
        "Swap Values",
        [
            Pin(1, "output", I32),
            Pin(3, "output", I32),
            Pin(12, "input", I32),
            Pin(13, "input", BOOL, wired=False),
            Pin(14, "input", I32),
        ],
    )
    result = generated.run(1, 2)
    assert (_out(result, 1), _out(result, 3)) == (2, 1)


def _cluster(named: bool) -> LVType:
    return LVType(
        kind=LVTypeKind.CLUSTER,
        typedef_name="Lib.lvlib:Point.ctl" if named else None,
        fields=[ClusterField("x", I32), ClusterField("y", I32), ClusterField("z", I32)],
    )


@pytest.mark.parametrize("named", [False, True])
def test_cluster_to_array_keeps_cluster_order(named):
    generated = generate_one(
        1169,
        "Cluster To Array",
        [Pin(0, "output", array_of(I32)), Pin(1, "input", _cluster(named))],
    )
    value = SimpleNamespace(z=3, x=1, y=2) if named else (1, 2, 3)
    assert generated.run(value) == [1, 2, 3]


def test_cluster_to_array_without_a_known_cluster_type_fails_loudly():
    with pytest.raises(Exception, match="Cluster To Array"):
        generate_one(
            1169,
            "Cluster To Array",
            [Pin(0, "output", array_of(I32)), Pin(1, "input", None)],
        )


@pytest.mark.parametrize(
    "value,expected",
    [
        (5, 5),
        (2.5, 2),
        (3.5, 4),
        (-2.5, -2),
        (1e30, 2**63 - 1),
        (-1e30, -(2**63)),
        (float("inf"), 2**63 - 1),
        (float("-inf"), -(2**63)),
        ([0.4, 1.5, [2.5]], [0, 2, [2]]),
    ],
)
def test_to_quad_integer(value, expected):
    generated = generate_one(
        1155,
        "To Quad Integer",
        [Pin(0, "output", I64), Pin(1, "input", scalar("NumFloat64"))],
    )
    assert generated.run(value) == expected


def test_to_quad_integer_does_not_round_nan():
    with pytest.raises(ValueError):
        lv.to_i64(float("nan"))


def test_temporary_directory():
    generated = generate_one(
        1435, "Temporary Directory", [Pin(0, "output", scalar("Path"))]
    )
    assert generated.run() == Path(tempfile.gettempdir())


def test_request_deallocation_generates_nothing_to_do():
    generated = generate_one(1610, "Request Deallocation", [Pin(0, "input", BOOL)])
    assert generated.run(True) is None


class Base(LabVIEWObject):
    pass


class Child(Base):
    pass


class Other(LabVIEWObject):
    pass


def test_preserve_run_time_class_returns_the_object():
    generated = generate_one(
        8018,
        "Preserve Run-Time Class",
        [
            Pin(0, "output", scalar("Refnum")),
            Pin(2, "input", scalar("Refnum")),
            Pin(3, "input", scalar("Refnum")),
        ],
    )
    child = Child()
    assert generated.run(Base(), child) is child


def test_preserve_run_time_class_rejects_another_class():
    other = Other()
    with pytest.raises(TypeError, match="Other"):
        preserve_run_time_class(Base(), other)
    assert preserve_run_time_class(LabVIEWObject(), other) is other


STRING_SPEC = "str"


def _flatten(anything_type: LVType, **pins: bool):
    return generate_one(
        1164,
        "Flatten To String",
        [
            Pin(
                2, "output", array_of(scalar("NumInt16")), wired=pins.get("type", False)
            ),
            Pin(3, "output", STR),
            Pin(9, "input", scalar("UnitUInt16"), wired=pins.get("order", False)),
            Pin(10, "input", BOOL, wired=pins.get("prepend", False)),
            Pin(11, "input", anything_type),
        ],
    )


def test_flatten_string_prepends_its_size_by_default():
    assert _flatten(STR).run("ABC") == "\x00\x00\x00\x03ABC"


def test_flatten_string_without_size():
    assert _flatten(STR, prepend=True).run(False, "ABC") == "ABC"


def test_flatten_integer_array_and_little_endian():
    kind = array_of(scalar("NumInt16"))
    assert _flatten(kind).run([1, -2]) == "\x00\x00\x00\x02\x00\x01\xff\xfe"
    little = _flatten(kind, order=True, prepend=True)
    assert little.run(2, True, [1, -2]) == "\x02\x00\x00\x00\x01\x00\xfe\xff"


def test_flatten_cluster_is_the_concatenation_of_its_elements():
    # NI's "Flattened Data": a string ABC and a 16-bit integer 4 is
    # 0000 0003 4142 4300 04.
    cluster = LVType(
        kind=LVTypeKind.CLUSTER,
        fields=[ClusterField("s", STR), ClusterField("n", scalar("NumInt16"))],
    )
    assert _flatten(cluster).run(("ABC", 4)) == "\x00\x00\x00\x03ABC\x00\x04"


def test_flatten_unflatten_round_trip():
    data = lv.flatten_to_string("héllo", "str")
    assert lv.unflatten_from_string(data, "str") == ("héllo", "")


def test_flatten_type_string_output_is_not_supported():
    generated = _flatten(STR, type=True)
    with pytest.raises(NotImplementedError, match="type string"):
        generated.run("A")


def test_flatten_of_an_unsupported_type_fails_loudly():
    generated = _flatten(scalar("LVVariant"))
    with pytest.raises(NotImplementedError):
        generated.run(object())


def _write(file_type: LVType, text_type: LVType, **pins: bool):
    return generate_one(
        8080,
        "Write to Text File",
        [
            Pin(1, "output", BOOL, wired=pins.get("cancelled", False)),
            Pin(3, "output", file_type, wired=pins.get("refnum", False)),
            Pin(10, "input", text_type),
            Pin(11, "input", file_type, wired=pins.get("file", True)),
        ],
    )


def test_write_text_file_to_a_path_replaces_the_contents(tmp_path: Path):
    target = tmp_path / "out.txt"
    target.write_text("old old old")
    _write(scalar("Path"), STR).run("hello\n", target)
    assert target.read_bytes() == ("hello" + os.linesep).encode()


def test_write_text_file_writes_array_elements_as_lines(tmp_path: Path):
    target = tmp_path / "lines.txt"
    _write(scalar("Path"), array_of(STR)).run(["a", "b"], target)
    assert target.read_bytes() == f"a{os.linesep}b{os.linesep}".encode()


def test_write_text_file_to_an_open_file_continues_at_its_position(tmp_path: Path):
    target = tmp_path / "open.bin"
    refnum = scalar("Refnum")
    generated = _write(refnum, STR, cancelled=True, refnum=True)
    with open(target, "w+b") as stream:
        result = generated.run("ab", stream)
        assert _out(result, 1) is False
        assert _out(result, 3) is stream
        generated.run("cd", stream)
        assert not stream.closed
    assert target.read_bytes() == b"abcd"


def test_write_text_file_with_a_relative_path_is_an_error():
    with pytest.raises(ValueError, match="absolute"):
        file_ops.write_text_file(Path("relative.txt"), "x")


def test_write_text_file_with_no_file_needs_a_dialog():
    with pytest.raises(NotImplementedError, match="dialog"):
        file_ops.write_text_file(None, "x")


def test_write_text_file_with_the_file_unwired_is_an_empty_path_error():
    with pytest.raises(ValueError, match="absolute"):
        _write(scalar("Path"), STR, file=False).run("x")


def test_outputs_after_an_error_output_get_their_own_expression(tmp_path: Path):
    """Entries whose first output is the error cluster pair each later output with
    its own expression (Variant To Data, New Data Value Reference, Read from Text
    File, Close File)."""
    to_data = generate_one(
        8003,
        "Variant To Data",
        [Pin(11, "output", I32), Pin(8, "input", scalar("LVVariant"))],
    )
    assert to_data.run(7) == 7
    new_reference = generate_one(
        2408,
        "New Data Value Reference",
        [Pin(3, "output", scalar("Refnum")), Pin(7, "input", I32)],
    )
    assert new_reference.run(9) == [9]
    read = generate_one(
        8070,
        "Read from Text File",
        [
            Pin(1, "output", BOOL),
            Pin(2, "output", STR),
            Pin(3, "output", scalar("Path")),
            Pin(11, "input", scalar("Path")),
        ],
    )
    target = tmp_path / "in.txt"
    target.write_text("abc")
    result = read.run(target)
    assert (_out(result, 1), _out(result, 2), _out(result, 3)) == (False, "abc", target)
    close = generate_one(
        8052,
        "Close File",
        [Pin(3, "output", scalar("Path")), Pin(7, "input", scalar("Refnum"))],
    )
    assert close.run(SimpleNamespace(name="x.txt")) == "x.txt"
