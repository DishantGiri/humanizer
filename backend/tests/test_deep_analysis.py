"""Tests for the 4-stage linguistic analysis pipeline (Macro, Sentence, Micro, Final Assessment)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import app
from services.quality_evaluator import evaluate_document_quality

SAMPLE = (
    "Clear writing helps teams share ideas without confusion. "
    "In today's fast-paced world, it is important to note that teams need simple plans. "
    "Short sentences keep readers engaged.\n\n"
    "Second paragraph builds on the first idea with concrete examples and steady pacing. "
    "Good structure makes every report easier to review."
)


def test_four_stage_evaluation_and_separation():
    rep = evaluate_document_quality(SAMPLE, original_text=SAMPLE)
    assert rep["macro"]["word_count"] > 30
    assert rep["macro"]["paragraph_count"] == 2
    assert len(rep["sentences"]) >= 4
    assert "sentence_id" in rep["sentences"][0]
    assert "start" in rep["sentences"][0] and "end" in rep["sentences"][0]
    assert "word_frequency_distribution" in rep["micro"]
    assert "overall_editorial_quality" in rep["assessment"]
    # AI signals remain strictly separate from editorial quality
    assert "ai_signals" in rep
    assert "overall_ai_percent" in rep["ai_signals"]


def test_deep_analysis_and_export_endpoints():
    client = TestClient(app)
    r = client.post("/api/analysis/deep", json={"text": SAMPLE})
    assert r.status_code == 200
    assert r.headers.get("cache-control") == "no-store"
    data = r.json()
    assert data["macro"]["paragraph_count"] == 2
    assert len(data["sentences"]) >= 4

    r_csv = client.post("/api/analysis/export", json={"text": SAMPLE, "format": "csv"})
    assert r_csv.status_code == 200
    assert "Sentence ID" in r_csv.text

    r_json = client.post("/api/analysis/export", json={"text": SAMPLE, "format": "json"})
    assert r_json.status_code == 200
    assert "assessment" in r_json.json()
