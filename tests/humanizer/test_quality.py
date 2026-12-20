"""Quality evaluation tests verifying real linguistic metrics (no simulated placeholders) and editorial rubric."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from services.linguistic_analyzer import analyze_linguistics
from services.quality_analyzer import build_quality_analysis
from config import RewriteLevel, RewriteMode

DATASET = json.loads((Path(__file__).parent / "test_dataset.json").read_text(encoding="utf-8"))


def test_linguistic_metrics_on_human_samples_are_real_and_bounded():
    samples = DATASET["human_written_samples"]
    assert len(samples) >= 1
    for sample in samples:
        metrics = analyze_linguistics(sample["text"])
        assert metrics["word_count"] > 0
        assert metrics["vocabulary_diversity"]["mtld"] > 0
        assert 0.0 <= metrics["vocabulary_diversity"]["mattr"] <= 1.0
        assert 0.0 <= metrics["lexical_density"] <= 1.0
        assert metrics["readability"]["flesch_reading_ease"] >= 0.0
        assert sum(metrics["pos_distribution"].values()) > 0


def test_quality_analysis_produces_complete_structure():
    doc = DATASET["documents"][0]["text"]
    qa = build_quality_analysis(doc, doc, RewriteMode.NATURAL, RewriteLevel.MODERATE)
    assert "before" in qa and "after" in qa
    assert "paraphrasing_depth" in qa
    assert "factual_preservation" in qa
    assert "content_type" in qa
    assert "ai_check" in qa
    assert qa["changed_sentences"] == 0
