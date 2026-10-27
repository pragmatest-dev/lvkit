"""The generated package mirrors the project's folders: a VI's module path is its
project-relative file path, each part put through one transform."""

from __future__ import annotations

import pytest

from lvkit.codegen.ast_utils import module_part
from lvkit.graph import InMemoryVIGraph
from lvkit.module_layout import (
    NAMELESS_PACKAGE,
    ModuleCollisionError,
    ModuleLayout,
    ModulePlace,
)


def _graph(*keys: str) -> InMemoryVIGraph:
    graph = InMemoryVIGraph()
    for key in keys:
        graph._vi_nodes[key] = set()  # noqa: SLF001
    return graph


def _layout(*keys: str, shared: frozenset[str] = frozenset()) -> ModuleLayout:
    return ModuleLayout(_graph(*keys), list(keys), shared)


def test_modules_mirror_the_folders_below_the_common_project_folder() -> None:
    layout = _layout(
        "/home/me/proj/Classes/TestCase/run.vi",
        "/home/me/proj/Classes/TestSuite/run.vi",
        "/home/me/proj/Support Files/1D Helper-X.vi",
    )
    assert layout.places["/home/me/proj/Classes/TestCase/run.vi"] == ModulePlace(
        ("classes", "testcase"), "run"
    )
    assert layout.places["/home/me/proj/Classes/TestSuite/run.vi"] == ModulePlace(
        ("classes", "testsuite"), "run"
    )
    assert layout.places["/home/me/proj/Support Files/1D Helper-X.vi"] == ModulePlace(
        ("support_files",), "var_1d_helper_x"
    )
    assert layout.nameless == []


def test_files_that_are_not_vis_keep_their_extension_in_the_module_name() -> None:
    layout = _layout("/p/a/Data.vi", "/p/a/Data.ctl")
    assert layout.places["/p/a/Data.vi"].module == "data"
    assert layout.places["/p/a/Data.ctl"].module == "datactl"


def test_a_vi_with_a_recorded_path_is_placed_by_that_path() -> None:
    layout = _layout("/p/a/x.vi", "<vilib>/Utility/error.llb/Clear Errors.vi")
    assert layout.places["<vilib>/Utility/error.llb/Clear Errors.vi"] == ModulePlace(
        ("vilib", "utility", "errorllb"), "clear_errors"
    )
    assert layout.nameless == []


def test_a_vi_with_neither_a_file_nor_a_recorded_path_is_counted() -> None:
    layout = _layout("/p/a/x.vi", "Build Path__ogtk.vi")
    assert layout.places["Build Path__ogtk.vi"] == ModulePlace(
        (NAMELESS_PACKAGE,), "build_path__ogtk"
    )
    assert layout.nameless == ["Build Path__ogtk.vi"]


def test_polymorphic_variants_take_no_module_and_the_wrapper_goes_beside_one() -> None:
    graph = _graph("/p/a/Wrap.vi", "/p/a/sub/Variant One.vi")
    layout = ModuleLayout(
        graph,
        ["/p/a/Wrap.vi", "/p/a/sub/Variant One.vi"],
        shared=frozenset({"/p/a/sub/Variant One.vi"}),
    )
    assert "/p/a/sub/Variant One.vi" not in layout.places
    place = layout.place_beside("Family.vi", "/p/a/sub/Variant One.vi")
    assert place == ModulePlace(("sub",), "family")


def test_two_files_that_transform_to_one_module_stop_generation_naming_both() -> None:
    with pytest.raises(ModuleCollisionError) as caught:
        _layout("/p/Foo Bar/x.vi", "/p/foo_bar/x.vi")
    assert "'/p/Foo Bar/x.vi'" in str(caught.value)
    assert "'/p/foo_bar/x.vi'" in str(caught.value)


def test_a_module_and_a_package_of_one_name_stop_generation() -> None:
    with pytest.raises(ModuleCollisionError, match="package of"):
        _layout("/p/a.vi", "/p/a/b.vi")


@pytest.mark.parametrize(
    "name", ["Run", "1D Array", "a b-c", "__x", "Ünï.cödé", "Foo.llb", "-", "9"]
)
def test_the_transform_is_valid_python_for_awkward_names(name: str) -> None:
    assert module_part(name).isidentifier()
