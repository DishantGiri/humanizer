"""Factual preservation tests covering numbers, dates, citations, URLs, negations, and entities."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from rewrite_quality import consistency_issue
from services.semantic_validator import check_preserved_entities

SOURCE = (
    "On March 14, 2025, Dr. Elena Rostova presented findings from 1,250 patients in Zurich and Boston "
    "(Smith et al., 2024). Blood pressure did not rise above 12.5 mmHg after 16 weeks, and $4.2 million "
    "funded the trial via https://example.org/trial."
)


def test_changed_number_currency_date_or_url_flagged():
    assert consistency_issue(SOURCE, SOURCE.replace("1,250", "1,520")) is not None
    assert consistency_issue(SOURCE, SOURCE.replace("$4.2", "$9.2")) is not None
    assert consistency_issue(SOURCE, SOURCE.replace("March 14", "April 14")) is not None
    assert consistency_issue(SOURCE, SOURCE.replace("https://example.org/trial", "https://example.org/other")) is not None


def test_flipped_negation_and_dropped_citation_flagged():
    assert consistency_issue(SOURCE, SOURCE.replace("did not rise", "did rise")) is not None
    assert consistency_issue(SOURCE, SOURCE.replace("(Smith et al., 2024)", "")) is not None


def test_entity_preservation_check():
    report = check_preserved_entities(SOURCE, SOURCE)
    assert report["missing_entities"] == []
    assert report["entity_preservation_rate"] == 100.0
    missing = check_preserved_entities(SOURCE, SOURCE.replace("Zurich", "Paris"))
    assert "Zurich" in missing["missing_entities"]
