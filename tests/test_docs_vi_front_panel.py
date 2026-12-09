"""A VI page draws the VI's front panel, then lists the controls and indicators
that are not on the connector pane under it."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from lvkit.docs import generate as docs_generate
from lvkit.docs.generate import generate_documents
from lvkit.docs.html_generator import HTMLDocGenerator
from lvkit.run_report import ProblemStage, RunProblems

from .conftest import SAMPLES_ROOT

MAIN = Path(__file__).parent / "corpus" / "issues" / "39" / "zorder-not-respected.vi"
RUN_VI = SAMPLES_ROOT / "JKI-VI-Tester/source/Classes/TestCase/run.vi"
SVG = '<svg id="fake-panel"><rect/></svg>'
OFF_PANE = [{"name": "bias", "type": "I32", "default_value": 0}]


def _page(tmp_path: Path, **data: object) -> str:
    generator = HTMLDocGenerator(tmp_path, "t", "vi")
    return generator._render_vi_page({"vi_name": "Main.vi", **data})


def _section(html: str) -> str:
    start = html.index('<section id="front-panel">')
    return html[start : html.index("</section>", start)]


def test_the_drawing_comes_first_then_the_off_pane_tables(tmp_path: Path) -> None:
    html = _page(
        tmp_path,
        front_panel_svg=SVG,
        off_pane_controls=OFF_PANE,
        off_pane_indicators=[{"name": "total", "type": "I32"}],
    )
    assert html.count('id="front-panel"') == 1
    section = _section(html)
    assert "<h2>Front Panel</h2>" in section
    drawing = re.search(r'<div class="diagram-container"[^>]*>(.*?)</div>', section)
    assert drawing is not None and drawing.group(1) == SVG
    controls = section.index("<h3>Controls not on the connector pane</h3>")
    indicators = section.index("<h3>Indicators not on the connector pane</h3>")
    assert section.index(SVG) < controls < indicators
    assert html.index("Outputs (Indicators)") < html.index('id="front-panel"')
    assert html.index('id="front-panel"') < html.index('id="dataflow"')


def test_a_drawing_alone_has_no_off_pane_headings(tmp_path: Path) -> None:
    section = _section(_page(tmp_path, front_panel_svg=SVG))
    assert SVG in section and "<h3>" not in section


def test_off_pane_tables_without_a_drawing_stay_under_the_heading(
    tmp_path: Path,
) -> None:
    section = _section(_page(tmp_path, off_pane_controls=OFF_PANE))
    assert "<h2>Front Panel</h2>" in section
    assert "<h3>Controls not on the connector pane</h3>" in section
    assert "<h3>Indicators" not in section and "<svg" not in section


def test_nothing_to_show_leaves_the_section_out(tmp_path: Path) -> None:
    assert 'id="front-panel"' not in _page(tmp_path)


def test_a_note_takes_the_place_of_the_drawing(tmp_path: Path) -> None:
    section = _section(_page(tmp_path, front_panel_note="Front panel unavailable."))
    assert '<div class="diagram-note">Front panel unavailable.</div>' in section


def test_a_panel_that_cannot_be_drawn_is_a_listed_problem_and_a_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise ValueError("no panel room")

    monkeypatch.setattr(docs_generate, "render_vi_front_panel", fail)
    project = tmp_path / "proj"
    (project / ".lvkit").mkdir(parents=True)
    shutil.copy(MAIN, project / "Main.vi")
    run = RunProblems()
    generate_documents(str(project), str(tmp_path / "out"), run=run)
    problems = run.report().problems
    assert any(
        p.stage == ProblemStage.DOCUMENT and "no panel room" in p.reason
        for p in problems
    )
    page = next((tmp_path / "out").rglob("Main.html")).read_text(encoding="utf-8")
    assert "Front panel unavailable: it could not be rendered." in _section(page)


@pytest.mark.needs_samples
@pytest.mark.skipif(not RUN_VI.exists(), reason="JKI VI Tester sample absent")
def test_run_vi_page_draws_its_front_panel(tmp_path: Path) -> None:
    generate_documents(str(RUN_VI), str(tmp_path / "out"))
    page = next((tmp_path / "out").rglob("*run.html")).read_text(encoding="utf-8")
    assert page.count('id="front-panel"') == 1
    assert "<svg" in _section(page)
