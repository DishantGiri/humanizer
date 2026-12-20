"""Tests verifying API output consistency, word count accuracy, cache key isolation, and Markdown fidelity."""

import sys
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app import app
from services.readability_analyzer import count_prose_words


def test_word_count_and_analysis_match_completed_output():
    md_doc = (
        "# Architecture Notes\n\n"
        "The **Gateway Proxy** handles 12,000 requests per second across regional edge clusters without dropping active connections during peak traffic windows each afternoon.\n\n"
        "Read the [handbook](https://example.com/very/long/url/path) and verify `MAX_WORKERS` before deploying updates to staging environments or shifting live production traffic."
    )
    rewritten = (
        "The **Gateway Proxy** processes 12,000 requests per second across regional edge clusters while keeping active connections open during peak traffic windows each afternoon.\n\n"
        "Check the [handbook](MDTOK0X) and confirm MDTOK1X before rolling out updates to staging environments or shifting live production traffic."
    )
    client = TestClient(app)
    with (
        patch("routes.rewrite.is_rate_limited", return_value=False),
        patch("routes.rewrite.get_cached_rewrite", return_value=None),
        patch("routes.rewrite.set_cached_rewrite"),
        patch("rewriter.TextRewriter._call_llm", return_value=rewritten),
    ):
        resp = client.post("/api/rewrite", json={"text": md_doc, "mode": "standard", "level": 2})
    assert resp.status_code == 200
    data = resp.json()
    final_text = data["rewritten_text"]
    assert final_text == data["rewritten"]
    assert data["analysis"]["after"]["word_count"] == data["rewritten_stats"]["word_count"]
    assert data["analysis"]["after"]["word_count"] == count_prose_words(final_text, is_markdown=True)
    assert "# Architecture Notes" in final_text
    assert "https://example.com/very/long/url/path" in final_text


def test_cache_keys_isolate_mode_level_and_format():
    captured_keys = []

    def fake_get(text, mode_key, level):
        captured_keys.append((mode_key, level))
        return None

    client = TestClient(app)
    sample = (
        "Reliable automated backups help small engineering teams recover rapidly from accidental deletions or sudden storage failures during busy release weeks. "
        "Testing restore procedures once every month ensures archived snapshots remain readable, complete, accurate, and ready whenever production incidents demand immediate rollback across regional clusters."
    )
    with (
        patch("routes.rewrite.is_rate_limited", return_value=False),
        patch("routes.rewrite.get_cached_rewrite", side_effect=fake_get),
        patch("routes.rewrite.set_cached_rewrite"),
        patch("rewriter.TextRewriter._call_llm", return_value=sample),
    ):
        client.post("/api/rewrite", json={"text": sample, "mode": "standard", "level": 2})
        client.post("/api/rewrite", json={"text": sample, "mode": "academic", "level": 4})
        client.post("/api/rewrite", json={"text": sample, "mode": "natural", "level": 4, "preserve_markdown": True})
        before_short_essay = len(captured_keys)
        client.post("/api/rewrite", json={"text": sample, "mode": "natural", "level": 4, "short_essay": True})

    assert len(set(captured_keys)) == 3
    assert len(captured_keys) == before_short_essay  # short_essay bypasses default cache
    assert all(k[0].startswith("voice-v7:") for k in captured_keys)


def test_long_document_limit_and_chunking():
    from config import MAX_INPUT_LENGTH, RewriteLevel, RewriteMode
    from humanize_pipeline import StandardHumanizePipeline

    assert MAX_INPUT_LENGTH >= 40_000

    # Build an ~850-word multi-paragraph plain document and confirm chunking calls rewrite >1 time
    para = (
        "Distributed systems engineers carefully track network tail latency, retry budgets, and memory pressure "
        "across regional API clusters during sustained peak traffic windows each quarter. "
        "Automated telemetry dashboards highlight slow database queries before checkout timeouts impact active customers. "
    ) * 3
    long_doc = "\n\n".join([para] * 8)
    assert len(long_doc.split()) > 700

    calls = []
    def fake_llm(sys_p, usr_p, **kw):
        calls.append(len(usr_p))
        return usr_p.split("<original_text>\n", 1)[1].split("\n</original_text>", 1)[0]

    with patch("rewriter.TextRewriter._call_llm", side_effect=fake_llm):
        StandardHumanizePipeline().process(long_doc, mode=RewriteMode.STANDARD, level=RewriteLevel.MODERATE)
    assert len(calls) >= 2
