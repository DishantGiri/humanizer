"""Tests keeping lexical similarity, semantic similarity, paraphrasing depth, and factual preservation separate."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from config import RewriteLevel
from services.semantic_validator import tfidf_cosine_similarity, validate_paragraphs_and_document

DATASET = json.loads((Path(__file__).parent / "test_dataset.json").read_text(encoding="utf-8"))


def test_paraphrasing_depth_and_factual_preservation_are_separate():
    orig = DATASET["documents"][5]["text"]
    # Identical text: 0% paraphrasing depth, 100% factual preservation
    same = validate_paragraphs_and_document(orig, orig, level=RewriteLevel.ULTRA)
    assert same["paraphrasing_depth"] == 0.0
    assert same["factual_preservation"] == 100.0
    assert same["fuzzy_similarity"] == 100.0

    # Deep paraphrase retaining all financial numbers and locations
    rephrased = (
        "In Q3 2025, total operating revenue climbed 14.2% from the prior year to reach $8.4 million. "
        "Renewed subscriptions accounted for $6.1 million, whereas 19 newly signed enterprise onboarding deals generated $2.3 million.\n\n"
        "Regional redundancy expansions in Tokyo and Frankfurt pushed storage expenses higher, raising operating costs by 6.5%. "
        "Even so, gross margin finished at 71.4%, exceeding the projected 69.0%.\n\n"
        "Leadership proposes investing $450,000 in retention software during Q4, because churn across mid-market accounts "
        "could rebound toward 4.2% by year-end without improved onboarding guides."
    )
    res = validate_paragraphs_and_document(orig[:len(orig)], rephrased, level=RewriteLevel.ULTRA)
    assert res["paraphrasing_depth"] > 20.0
    assert tfidf_cosine_similarity(orig, rephrased) > 20.0
    assert isinstance(res["fuzzy_similarity"], float)
