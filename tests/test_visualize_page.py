"""The page ``lvkit visualize`` writes: text stored in a VI is shown as text,
never read as HTML or run as script, and the graph is the one asked for.

The VI is a tiny one whose string constant, SubVI name and case selector value
hold markup. The page's data is read back as JSON, and the page is driven in a
headless Chrome (``tests/browser.py``), where the click panel, the hover box and
the node labels must hold that text literally. ``href`` is in the text because
pyvis's page shows node titles as HTML once one of them contains it. Each kind of
structure is named, with its frames, as the other views name it. The dataflow
graph is of the VI given, coloured as its legend says, and the same every run.
"""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from lvkit import cli
from tests.browser import find_chrome
from tests.case_structure_fixture import FrameSpec
from tests.error_diagrams import (
    BOOL,
    STR,
    Project,
    Vi,
    bundle,
    project,  # noqa: F401  (the fixture)
    unbundle,
)
from tests.structure_diagrams import (
    EVENT_TIMEOUT,
    disable_structure,
    event_structure,
    flat_sequence,
    frame_diagram,
    loop,
    main_xml,
    root_diagram,
    stacked_sequence,
)
from tests.timed_diagrams import diagram, timed_loop, timed_sequence

pytest.importorskip("pyvis")

_CHROME = find_chrome()
_needs_chrome = pytest.mark.skipif(
    _CHROME is None and not os.environ.get("LVKIT_REQUIRE_CHROME"),
    reason="no headless Chrome",
)

MARKUP = '<a href="x"><img src=x onerror="window.ran=1"></a></script>&amp;'
SUBVI = "<img src=x onerror=window.ran=1>&amp;.vi"

# Clicks and hovers every node, then writes what the page shows as JSON. The nodes
# are laid out far apart, and each hover starts once the box before it is closed.
_STEPS_JS = """
(async function() {
  const wait = ms => new Promise(done => setTimeout(done, ms));
  const markup = "a, img, script";
  const shownBox = () => {
    const box = document.querySelector("div.vis-tooltip");
    return box && box.style.visibility === "visible" ? box : null;
  };
  const until = async (what, ready) => {
    for (let tries = 0; tries < 100; tries++) {
      if (ready()) return;
      await wait(50);
    }
    throw new Error("never happened: " + what);
  };
  const point = at => {
    const canvas = document.querySelector("#mynetwork canvas");
    const box = canvas.getBoundingClientRect();
    canvas.dispatchEvent(new MouseEvent("mousemove", {
      clientX: box.left + at.x, clientY: box.top + at.y, bubbles: true}));
  };
  network.setOptions({physics: false});
  nodes.getIds().forEach((id, i) => network.moveNode(id, i * 5000, 0));
  const out = {idle: document.getElementById("propContent").textContent, nodes: []};
  for (const node of nodes.get()) {
    network.body.emitter.emit("click", {nodes: [node.id]});
    const panel = document.getElementById("propContent");
    const center = network.getPosition(node.id);
    network.moveTo({position: center, scale: 1});
    network.redraw();
    point({x: 5, y: 5});
    await until("the last hover box closed", () => !shownBox());
    point(network.canvasToDOM(center));
    await until("the hover box of " + node.label, shownBox);
    const hover = shownBox();
    out.nodes.push({
      label: node.label,
      drawn: network.body.nodes[node.id].labelModule.elementOptions.label,
      panel: panel.innerText,
      panelMarkup: panel.querySelectorAll(markup).length,
      hover: hover.innerText,
      hoverMarkup: hover.querySelectorAll(markup).length,
    });
  }
  network.body.emitter.emit("click", {nodes: []});
  out.cleared = document.getElementById("propContent").textContent;
  out.ran = window.ran === undefined ? "no" : "yes";
  const pre = document.createElement("pre");
  pre.id = "lvkit-result";
  pre.textContent = JSON.stringify(out);
  document.body.appendChild(pre);
})();
"""


@pytest.fixture
def heap(tmp_path: Path) -> Path:
    """A string constant wired to a SubVI call, and a string case structure."""
    raw = MARKUP.encode("latin-1")
    vi = Vi("T.vi")
    text = vi.constant(STR, f"{len(raw):08X}{raw.hex().upper()}")
    vi.wire(text, vi.subvi(SUBVI, x=(0, STR, False))["x"])
    vi.case(
        "string", STR, [FrameSpec(), FrameSpec(strings=(MARKUP,))], default_frame=0
    )
    return _write(vi, tmp_path)


def _write(vi: Vi, folder: Path) -> Path:
    block_diagram, panel, main = vi.files()
    path = folder / "T_BDHb.xml"
    path.write_text(block_diagram, encoding="utf-8")
    (folder / "T_FPHb.xml").write_text(panel, encoding="utf-8")
    (folder / "T.xml").write_text(main, encoding="utf-8")
    return path


def _page(heap: Path, mode: str, monkeypatch: pytest.MonkeyPatch) -> Path:
    page = heap.parent / f"{mode}.html"
    # pyvis copies its own scripts into ``lib`` in the current folder.
    monkeypatch.chdir(heap.parent)
    command = ["lvkit", "visualize", str(heap), "--mode", mode, "-o", str(page)]
    monkeypatch.setattr(sys, "argv", [*command, "--no-auto-vilib"])
    assert cli.main() == 0
    return page


def _data(page: Path, name: str) -> list[dict]:
    text = page.read_text(encoding="utf-8")
    found = re.search(rf"{name} = new vis\.DataSet\((\[.*?\])\);", text)
    assert found
    return json.loads(found.group(1))


def _nodes(page: Path) -> list[dict]:
    return _data(page, "nodes")


def _drive(page: Path) -> dict:
    """What ``_STEPS_JS`` reports; vis-network is the copy pyvis ships."""
    if _CHROME is None:
        pytest.fail("LVKIT_REQUIRE_CHROME is set but no Chrome was found")
    text, count = re.subn(
        r'<script\s[^>]*src="[^"]*vis-network\.min\.js"[^>]*>',
        '<script src="lib/vis-9.1.2/vis-network.min.js">',
        page.read_text(encoding="utf-8"),
    )
    assert count == 1
    driven = page.with_name(f"driven_{page.name}")
    driven.write_text(f"{text}<script>{_STEPS_JS}</script>", encoding="utf-8")
    done = subprocess.run(
        [
            _CHROME,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--window-size=1600,1200",
            "--virtual-time-budget=20000",
            "--dump-dom",
            driven.as_uri(),
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
        encoding="utf-8",
    )
    found = re.search(r'<pre id="lvkit-result">(.*?)</pre>', done.stdout, re.S)
    assert found, done.stderr[-2000:]
    return json.loads(html.unescape(found.group(1)))


def test_dataflow_nodes_carry_the_text_of_the_vi_as_plain_lines(
    heap: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    nodes = {n["label"]: n for n in _nodes(_page(heap, "dataflow", monkeypatch))}
    case_label = "Case Structure [2 frames]"
    assert set(nodes) == {f"'{MARKUP}'", SUBVI.removesuffix(".vi"), case_label}
    constant = nodes[f"'{MARKUP}'"]["details"].split("\n")
    assert constant[2:6] == ["", "Outputs:", "  [0] idx0: String", ""]
    assert constant[6] == f"Value: '{MARKUP}'"
    call = nodes[SUBVI.removesuffix(".vi")]["details"].split("\n")
    assert call[0] == f"vi: {SUBVI}"
    case = nodes[case_label]["details"].split("\n")
    assert case[case.index("Frames:") + 1 :] == ["  Default", f'  "{MARKUP}"']


def test_a_wire_carries_the_names_of_the_terminals_it_joins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vi = Vi("T.vi")
    read, write = unbundle(vi, [("source", STR)]), bundle(vi, [("source", STR)])
    vi.wire(read["source"], write["source"])
    page = _page(_write(vi, tmp_path), "dataflow", monkeypatch)
    ids = {node["label"]: node["id"] for node in _nodes(page)}
    (wire,) = _data(page, "edges")
    assert wire["from"] == ids["Unbundle By Name"]
    assert wire["to"] == ids["Bundle By Name"]
    assert wire["details"] == "source → source"
    assert "title" not in wire


def _frames(uid: int) -> list[str]:
    return [frame_diagram(uid, uid + 1, []), frame_diagram(uid + 2, uid + 3, [])]


@pytest.mark.parametrize(
    ("structure", "label", "frames"),
    [
        (
            flat_sequence(
                500, [(510 + i, [], xml) for i, xml in enumerate(_frames(520))]
            ),
            "Flat Sequence [2 frames]",
            ["  0", "  1"],
        ),
        (
            stacked_sequence(500, [], _frames(520)),
            "Stacked Sequence [2 frames]",
            ["  0", "  1"],
        ),
        (
            event_structure(500, [], _frames(520)[:1], [EVENT_TIMEOUT]),
            "Event Structure [1 frame]",
            ["  [0] Timeout"],
        ),
        (loop("whileLoop", 500, [], _frames(520)[0]), "While Loop", None),
        (loop("forLoop", 500, [], _frames(520)[0]), "For Loop", None),
    ],
    ids=["flat", "stacked", "event", "while", "for"],
)
def test_each_structure_is_named_with_its_frames(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    structure: str,
    label: str,
    frames: list[str] | None,
) -> None:
    path = tmp_path / "T_BDHb.xml"
    path.write_text(root_diagram([structure], [], []), encoding="utf-8")
    (tmp_path / "T.xml").write_text(main_xml(), encoding="utf-8")
    (node,) = _nodes(_page(path, "dataflow", monkeypatch))
    assert node["label"] == label
    details = node["details"].split("\n")
    assert details[0] == "structure: 500"
    shown = details[details.index("Frames:") + 1 :] if "Frames:" in details else None
    assert shown == frames


@pytest.mark.parametrize(
    ("structure", "name", "frames"),
    [
        (
            disable_structure(500, [], _frames(520)),
            "Diagram Disable structure",
            ["  Enabled", "  Disabled"],
        ),
        (
            disable_structure(
                500, [], _frames(520), conditions=[["Simulation", "True"], []]
            ),
            "Conditional Disable structure",
            ["  Simulation==True (active: True)", "  Default"],
        ),
        (
            disable_structure(500, [], _frames(520), type_specialization=True),
            "Type Specialization structure",
            ["  [0] (active: True)", "  [1]"],
        ),
    ],
    ids=["diagram", "conditional", "type-specialization"],
)
def test_a_disable_structure_says_which_kind_it_is_and_what_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    structure: str,
    name: str,
    frames: list[str],
) -> None:
    path = tmp_path / "T_BDHb.xml"
    path.write_text(root_diagram([structure], [], []), encoding="utf-8")
    (tmp_path / "T.xml").write_text(main_xml(), encoding="utf-8")
    (node,) = _nodes(_page(path, "dataflow", monkeypatch))
    assert node["label"] == "Disable Structure [2 frames]"
    details = node["details"].split("\n")
    assert details[0] == f"{name}: 500"
    assert details[details.index("Frames:") + 1 :] == frames


@pytest.mark.parametrize(
    ("structure", "label", "data_nodes"),
    [
        (timed_loop(), "Timed Loop", {"Left Data Node", "Right Data Node"}),
        (timed_sequence(), "Timed Sequence [1 frame]", set()),
    ],
    ids=["loop", "sequence"],
)
def test_a_timed_structure_and_its_data_nodes_have_labviews_names(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    structure: str,
    label: str,
    data_nodes: set[str],
) -> None:
    path = tmp_path / "T_BDHb.xml"
    path.write_text(diagram(structure), encoding="utf-8")
    labels = [node["label"] for node in _nodes(_page(path, "dataflow", monkeypatch))]
    assert label in labels
    assert data_nodes <= set(labels)
    assert "XDataNode" not in labels


def _boolean_case(vi: Vi) -> None:
    specs = [FrameSpec(ranges=((1, 1),)), FrameSpec(ranges=((0, 0),))]
    vi.case("boolean", BOOL, specs, default_frame=1)


def _string_case_whose_default_has_a_value(vi: Vi) -> None:
    specs = [FrameSpec(strings=("stop",)), FrameSpec(strings=("go",))]
    vi.case("string", STR, specs, default_frame=0)


@pytest.mark.parametrize(
    ("place", "label", "frames"),
    [
        (_boolean_case, "Case Structure [2 frames]", ["  True", "  False"]),
        (
            _string_case_whose_default_has_a_value,
            "Case Structure [2 frames]",
            ['  "stop", Default', '  "go"'],
        ),
    ],
)
def test_a_frame_is_labelled_as_the_other_views_label_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    place: Callable[[Vi], None],
    label: str,
    frames: list[str],
) -> None:
    vi = Vi("T.vi")
    place(vi)
    (node,) = _nodes(_page(_write(vi, tmp_path), "dataflow", monkeypatch))
    assert node["label"] == label
    details = node["details"].split("\n")
    assert details[details.index("Frames:") + 1 :] == frames


def test_the_dataflow_graph_is_of_the_vi_given_not_of_a_subvi_it_loads(
    project: Project,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = Vi("Called.vi")
    called.disable(2)
    project.add(called)
    caller = Vi("Caller.vi")
    caller.subvi("Called.vi")
    path = project.add(caller)
    page = tmp_path / "graph.html"
    monkeypatch.chdir(tmp_path)
    command = ["lvkit", "visualize", str(path), "--no-auto-vilib", "-o", str(page)]
    monkeypatch.setattr(sys, "argv", command)
    assert cli.main() == 0
    assert [node["label"] for node in _nodes(page)] == ["Called"]


def test_nodes_have_the_colours_the_legend_gives(
    heap: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = _page(heap, "dataflow", monkeypatch)
    legend = dict(
        re.findall(
            r'color:(#\w+)">[■◆●]</span> (SubVI|Structure|Constant)',
            page.read_text(encoding="utf-8"),
        )
    )
    colours = {word: colour for colour, word in legend.items()}
    assert {node["label"]: node["color"] for node in _nodes(page)} == {
        f"'{MARKUP}'": colours["Constant"],
        SUBVI.removesuffix(".vi"): colours["SubVI"],
        "Case Structure [2 frames]": colours["Structure"],
    }


def test_nodes_and_wires_are_in_diagram_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The graph keeps a VI's nodes in a set, which each run orders differently."""
    vi = Vi("T.vi")
    for _ in range(8):
        vi.wire(vi.constant(STR, "00000000"), bundle(vi, [("source", STR)])["source"])
    page = _page(_write(vi, tmp_path), "dataflow", monkeypatch)

    def uids(items: list[dict], end: str) -> list[int]:
        return [int(item[end].rsplit("::", 1)[1]) for item in items]

    nodes, wires = uids(_nodes(page), "id"), uids(_data(page, "edges"), "from")
    assert (len(nodes), len(wires)) == (16, 8)
    assert nodes == sorted(nodes)
    assert wires == sorted(wires)


def test_a_folder_without_a_vi_stops_and_writes_no_page(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = tmp_path / "empty"
    folder.mkdir()
    page = tmp_path / "graph.html"
    command = ["lvkit", "visualize", str(folder), "--no-auto-vilib", "-o", str(page)]
    monkeypatch.setattr(sys, "argv", command)
    assert cli.main() == 1
    shown = capsys.readouterr()
    assert "no VI was loaded, so there is no dataflow to draw" in shown.err
    assert "Graph saved" not in shown.out
    assert not page.exists()


@pytest.mark.parametrize("mode", ["dataflow", "deps"])
def test_no_markup_of_the_vi_reaches_the_page_source(
    heap: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    page = _page(heap, mode, monkeypatch)
    assert all("title" not in node for node in _nodes(page))
    text = page.read_text(encoding="utf-8")
    assert "<img" not in text
    assert "popup.innerHTML" not in text


@_needs_chrome
@pytest.mark.parametrize("mode", ["dataflow", "deps"])
def test_the_panel_hover_box_and_label_show_the_text_literally(
    heap: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    page = _page(heap, mode, monkeypatch)
    shown = _drive(page)
    written = _nodes(page)
    assert shown["ran"] == "no"
    assert shown["idle"] == shown["cleared"] == "Click a node to see details"
    assert len(shown["nodes"]) == len(written) > 1
    for seen, node in zip(shown["nodes"], written, strict=True):
        assert seen["drawn"] == seen["label"] == node["label"]
        assert seen["panel"] == f"{node['label']}\n\n{node['details']}"
        assert seen["hover"] == node["details"]
        assert seen["panelMarkup"] == seen["hoverMarkup"] == 0
