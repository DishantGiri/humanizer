"""Tests for the modular dictionary service (WordNet + wordfreq + spaCy + offline fallback)."""

from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from app import app
from services.dictionary_service import (
    dictionary_capabilities,
    get_contextual_simple_synonym,
    lookup_word,
    rank_by_simplicity,
)


def test_offline_lookup_and_capabilities():
    caps = dictionary_capabilities()
    assert caps["simple_words_json"] is True
    res = lookup_word("vibrant")
    assert res["simple_replacement"] == "lively"
    assert "lively" in res["recommended_simple_synonyms"]

    # Fuzzy match works offline when word is slightly misspelled
    near = lookup_word("vibrnt")
    assert "vibrant" in near["similar_words"]


def test_rank_by_simplicity_prefers_high_zipf_common_words():
    scores = {"pulchritudinous": 1.2, "lovely": 4.9, "pretty": 5.3, "comely": 1.8}
    with patch("services.dictionary_service._wordfreq_fn", return_value=lambda w, _l: scores.get(w, 0.0)):
        ranked = rank_by_simplicity(["pulchritudinous", "lovely", "pretty", "comely"])
    assert [r["word"] for r in ranked] == ["pretty", "lovely", "comely", "pulchritudinous"]


def test_contextual_simple_synonym_checks_curated_dictionary_first():
    assert get_contextual_simple_synonym("utilize") == "use"
    assert get_contextual_simple_synonym("congregate") == "gather"


def test_dictionary_and_metrics_endpoints():
    client = TestClient(app)
    resp = client.get("/api/dictionary/vibrant")
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    data = resp.json()
    assert data["simple_replacement"] == "lively"
    assert "backends" in data

    too_long = client.get("/api/dictionary/" + "a" * 80)
    assert too_long.status_code == 422

    metrics = client.get("/api/system/metrics")
    assert metrics.status_code == 200
    assert "dictionary_backends" in metrics.json()
