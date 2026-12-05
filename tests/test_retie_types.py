"""A class type whose file could not be tied while a cycle of files was loading is
tied once the load has finished (``graph/retie_types.py``)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.retie_types import retie_unresolved_types
from lvkit.graph.type_records import NamedRecord, TypeRecords
from lvkit.models import LVType, LVTypeKind
from lvkit.parser.models import ParsedDependencyRef

CLASS_NAME = "Lib.lvlib:Thing.lvclass"


def _class_type() -> LVType:
    return LVType(
        kind=LVTypeKind.PRIMITIVE,
        underlying_type="Refnum",
        ref_type="UDClassInst",
        classname=CLASS_NAME,
    )


class _Graph:
    """A VI ``vi`` whose records, at the first tie, held no record of the class;
    the control ``ctl`` it is nested in records it once its load is done."""

    def __init__(self, terminal_type: LVType) -> None:
        self.records: dict[str, TypeRecords] = {
            "vi": TypeRecords(
                owners=("Lib.lvlib",),
                records=(),
                nested=("ctl",),
                resolved={CLASS_NAME.casefold(): None},
            ),
            "ctl": TypeRecords(
                owners=("Lib.lvlib",),
                records=(NamedRecord("Thing.lvclass", 3, "thing.lvclass", True),),
                nested=(),
            ),
        }
        node = SimpleNamespace(
            lv_type=None, terminals=[SimpleNamespace(lv_type=terminal_type)]
        )
        self.nodes = [node]

        self._untied_type_vis: set[str] = {"vi"}

    def type_records_of(self, key: str) -> TypeRecords | None:
        return self.records.get(key)

    def iter_nodes(self, key: str) -> list[Any]:
        return self.nodes

    def recorded_type_key(self, file_key: str, lv_type: LVType) -> str | None:
        from lvkit.graph.type_records import resolve_type

        return resolve_type(file_key, lv_type, self.type_records_of)

    def is_strict_typedef(self, lv_type: LVType) -> bool:
        return False

    def recorded_ref(self, key: str, caller: str) -> ParsedDependencyRef | None:
        return None

    def recorded_path(self, key: str) -> str | None:
        return None

    tie_type = InMemoryVIGraph.tie_type
    stored_path = InMemoryVIGraph.stored_path


def test_a_class_type_left_without_a_file_is_tied_after_the_load() -> None:
    lv_type = _class_type()
    graph = _Graph(lv_type)
    retie_unresolved_types(graph)  # type: ignore[arg-type]
    assert lv_type.file_key == "thing.lvclass"


def test_a_vi_whose_tie_did_not_miss_is_not_walked() -> None:
    lv_type = _class_type()
    graph = _Graph(lv_type)
    graph._untied_type_vis.clear()
    retie_unresolved_types(graph)  # type: ignore[arg-type]
    assert lv_type.file_key is None


def test_the_recorded_misses_are_cleared_after_the_retie() -> None:
    graph = _Graph(_class_type())
    retie_unresolved_types(graph)  # type: ignore[arg-type]
    assert graph._untied_type_vis == set()


def test_a_type_already_tied_is_not_touched() -> None:
    lv_type = _class_type()
    lv_type.file_key = "elsewhere.lvclass"
    graph = _Graph(lv_type)
    retie_unresolved_types(graph)  # type: ignore[arg-type]
    assert lv_type.file_key == "elsewhere.lvclass"


def test_a_class_no_record_names_stays_without_a_file() -> None:
    lv_type = _class_type()
    graph = _Graph(lv_type)
    graph.records["ctl"] = TypeRecords(owners=(), records=(), nested=())
    retie_unresolved_types(graph)  # type: ignore[arg-type]
    assert lv_type.file_key is None


class _TypedefGraph(_Graph):
    """A VI ``vi`` that records two controls with one file name, ``x.ctl``, in
    different folders; each is the typedef of one type id."""

    def __init__(self) -> None:
        super().__init__(_class_type())
        self.records["vi"] = TypeRecords(
            owners=(),
            records=(
                NamedRecord("x.ctl", 2, "a/x.ctl", True, (1,)),
                NamedRecord("x.ctl", 2, "b/x.ctl", True, (2,)),
            ),
            nested=(),
        )
        self.tokens = {"a/x.ctl": ["", "a", "x.ctl"], "b/x.ctl": ["", "b", "x.ctl"]}

    def recorded_ref(self, key: str, caller: str) -> ParsedDependencyRef | None:
        tokens = self.tokens.get(key)
        if tokens is None:
            return None
        return ParsedDependencyRef(name="x.ctl", path_tokens=tokens, path_type=1)


def _typedef_type(type_id: int) -> LVType:
    return LVType(
        kind=LVTypeKind.PRIMITIVE,
        underlying_type="NumInt32",
        typedef_name="x.ctl",
        type_id=type_id,
    )


def test_two_typedefs_with_one_file_name_each_carry_their_own_stored_path() -> None:
    graph = _TypedefGraph()
    first, second = _typedef_type(1), _typedef_type(2)
    graph.tie_type("vi", first)  # type: ignore[arg-type]
    graph.tie_type("vi", second)  # type: ignore[arg-type]
    assert (first.file_key, first.typedef_path) == ("a/x.ctl", "./a/x.ctl")
    assert (second.file_key, second.typedef_path) == ("b/x.ctl", "./b/x.ctl")


def test_a_typedef_no_record_gives_a_file_has_no_path() -> None:
    graph = _TypedefGraph()
    lonely = _typedef_type(3)
    graph.records["vi"] = TypeRecords(owners=(), records=(), nested=())
    graph.tie_type("vi", lonely)  # type: ignore[arg-type]
    assert (lonely.file_key, lonely.typedef_path) == (None, None)
