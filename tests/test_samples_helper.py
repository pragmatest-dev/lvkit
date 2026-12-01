"""A sample that was not pulled skips the tests that read it; a file missing from a
sample that WAS pulled is a real failure, never a skip (it can be a wrong path
lvkit built)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests import samples


@pytest.fixture
def corpus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "samples"
    (root / "Pulled" / "Examples").mkdir(parents=True)
    (root / "Pulled" / "Examples" / "There.vi").write_bytes(b"")
    monkeypatch.setattr(samples, "SAMPLES_ROOT", root)
    return root


def test_a_sample_that_was_not_pulled_is_missing(corpus: Path) -> None:
    assert samples.missing_sample("NotPulled/Examples/A.vi") == Path(
        "NotPulled/Examples/A.vi"
    )
    assert samples.missing_sample(corpus / "NotPulled" / "A.vi") == Path(
        "NotPulled/A.vi"
    )


def test_a_file_missing_from_a_pulled_sample_is_not_a_missing_sample(
    corpus: Path,
) -> None:
    assert samples.missing_sample("Pulled/Examples/Gone.vi") is None
    assert samples.missing_sample("Pulled/Examples/There.vi") is None


def test_sample_skips_only_for_a_sample_that_was_not_pulled(corpus: Path) -> None:
    with pytest.raises(pytest.skip.Exception, match="NotPulled/A.vi"):
        samples.sample("NotPulled/A.vi")
    assert samples.sample("Pulled/Examples/Gone.vi") == (
        corpus / "Pulled" / "Examples" / "Gone.vi"
    )
