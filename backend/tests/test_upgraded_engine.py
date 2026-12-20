"""Comprehensive pytest suite for the upgraded linguistic engine, 7-stage humanizer, Ultra mode, quality analysis, and streaming/sentence APIs."""

import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import app
from config import RewriteLevel, RewriteMode
from humanize_pipeline import StandardHumanizePipeline
from services.document_analyzer import analyze_document
from services.linguistic_analyzer import analyze_linguistics
from services.quality_analyzer import build_quality_analysis
from services.readability_analyzer import count_prose_words
from services.semantic_validator import validate_paragraphs_and_document


SHORT_ESSAY = (
    "Remote engineering teams rely on written design documents to coordinate complex work across time zones. "
    "When specifications stay vague, developers waste days guessing edge cases and rebuilding interfaces. "
    "Clear examples, explicit failure modes, and concrete benchmarks save hours of review."
)

ACADEMIC_TEXT = (
    "In 2024, researchers at Stanford University evaluated 14 distributed consensus protocols across 380 cluster nodes. "
    "Furthermore, the empirical measurements demonstrated that batching network frames reduced median tail latency by 34%. "
    "However, fault recovery remained sensitive to network partition duration exceeding 120 ms."
)

TECHNICAL_TEXT = (
    "The ingestion worker reads JSON payloads from Kafka topic `events-v2` and normalizes ISO-8601 timestamps across every regional partition. "
    "When throughput exceeds 4,500 events/sec, backpressure triggers an exponential backoff starting at 250 ms to protect downstream storage. "
    "Operators monitor `pg_stat_activity` and Redis memory fragmentation ratios on port 6379 throughout peak deployment windows."
)

MARKDOWN_DOC = """# Quarterly Latency Report

The **Gateway Proxy** handled 12,400 requests per second during the March 2025 rollout without dropping active client connections or timing out upstream workers.

## Service Breakdown

| Service | P95 Latency | Error Rate |
| :--- | :---: | ---: |
| Auth API | 18 ms | 0.01% |
| Rewrite Core | 145 ms | 0.04% |

- Check the [runbook](https://example.com/ops/runbook-long-url-path) and verify `MAX_WORKERS` before scaling cluster capacity.
- Coordinate any schema migration with Dr. Patel on Friday morning prior to release.
"""

NAMES_AND_STATS_TEXT = (
    "On March 14, 2025, Dr. Elena Rostova presented findings from 1,250 patients in Zurich and Boston. "
    "Blood pressure dropped by 12.5 mmHg in 68% of participants after 16 weeks of treatment. "
    "The World Health Organization noted that $4.2 million funded the three-year clinical study."
)

LONG_ARTICLE = " ".join([
    "Urban transit agencies have spent the past decade replacing paper fare cards with contactless readers across subway stations.",
    "Early deployments in London and Singapore showed that tap-to-pay gates speed up boarding by roughly 22% during rush hour.",
    "Still, legacy bus fleets often lack reliable cellular links, forcing engineers to cache cryptographic keys locally on each validator.",
    "When a bus returns to its depot at night, batch synchronization reconciles offline transactions and flags expired tokens.",
    "Transit planners in Toronto and Chicago also learned that clear signage matters more than raw hardware speed for first-time riders.",
    "Without simple visual prompts at turnstiles, commuters hesitate for several seconds and create bottlenecks behind them.",
    "Maintenance crews track reader uptime every week, replacing worn NFC antennas before winter salt corrodes the outer housings.",
    "By pairing resilient hardware with straightforward rider guidance, mid-sized cities cut fare evasion by 15% in 2024.",
])


@pytest.fixture
def client():
    with (
        patch("routes.rewrite.is_rate_limited", return_value=False),
        patch("routes.rewrite.get_cached_rewrite", return_value=None),
        patch("routes.rewrite.set_cached_rewrite"),
    ):
        yield TestClient(app)


def test_real_linguistic_analysis_metrics_and_short_document_handling():
    short = "Python scripts parse CSV files quickly."
    short_metrics = analyze_linguistics(short)
    assert short_metrics["short_document"] is True
    assert short_metrics["word_count"] == 6
    assert short_metrics["vocabulary_diversity"]["mtld"] > 0
    assert 0.0 <= short_metrics["vocabulary_diversity"]["mattr"] <= 1.0
    assert 0.0 <= short_metrics["lexical_density"] <= 1.0
    assert sum(short_metrics["pos_distribution"].values()) >= 6

    rich_metrics = analyze_linguistics(ACADEMIC_TEXT)
    assert rich_metrics["sentence_count"] == 3
    assert rich_metrics["vocabulary_diversity"]["mtld"] > 0
    assert rich_metrics["vocabulary_diversity"]["mattr"] > 0
    assert rich_metrics["transition_usage"]["formulaic_count"] >= 1
    assert len(rich_metrics["named_entities"]) >= 1
    assert rich_metrics["readability"]["flesch_reading_ease"] >= 0.0


def test_markdown_word_count_consistency():
    # Markdown markup tokens (#, |, :---, URLs, backticks) must not inflate prose word counts
    prose_words = count_prose_words(MARKDOWN_DOC, is_markdown=True)
    raw_split = len(MARKDOWN_DOC.split())
    assert prose_words < raw_split
    qa = build_quality_analysis(MARKDOWN_DOC, MARKDOWN_DOC, RewriteMode.STANDARD, RewriteLevel.MODERATE, is_markdown=True)
    assert qa["before"]["word_count"] == prose_words
    assert qa["after"]["word_count"] == prose_words


def test_ultra_mode_supports_reordering_and_structural_rewriting():
    # Reorder sentences and rephrase heavily while preserving all facts, numbers, and named entities
    ultra_rewrite = (
        "Funded by $4.2 million over three years, a clinical study led by Dr. Elena Rostova saw 68% of its 1,250 "
        "participants lower their blood pressure by 12.5 mmHg after 16 weeks. "
        "The World Health Organization highlighted these outcomes following Dr. Elena Rostova's March 14, 2025 "
        "presentation covering patients in Boston and Zurich."
    )
    with patch("rewriter.TextRewriter._call_llm", return_value=ultra_rewrite):
        pipeline = StandardHumanizePipeline()
        out = pipeline.process(
            NAMES_AND_STATS_TEXT,
            mode=RewriteMode.ACADEMIC,
            level=RewriteLevel.ULTRA,
        )
    assert "1,250" in out
    assert "12.5 mmHg" in out
    assert "$4.2 million" in out
    assert "Elena Rostova" in out
    assert out != NAMES_AND_STATS_TEXT

    validation = validate_paragraphs_and_document(NAMES_AND_STATS_TEXT, out, level=RewriteLevel.ULTRA)
    assert validation["fact_issue"] is None
    assert "12.5 mmHg" in validation["preserved_entities"] or "Elena Rostova" in validation["preserved_entities"]


@pytest.mark.parametrize("mode", ["standard", "fluency", "natural", "professional", "academic", "creative"])
@pytest.mark.parametrize("level", [1, 2, 3, 4])
def test_all_six_modes_and_four_levels_api_response_structure(client, mode, level):
    # Produce a valid mode/level-aware rewrite with preserved numbers and entities
    rewritten_sample = (
        "During 2024, Stanford University researchers tested 14 distributed consensus protocols on 380 cluster nodes. "
        "Measured results showed that frame batching lowered median tail latency by 34%. "
        "Even so, recovery lagged whenever partitions lasted longer than 120 ms."
    )
    with patch("rewriter.TextRewriter._call_llm", return_value=rewritten_sample) as mock_llm:
        resp = client.post(
            "/api/rewrite",
            json={"text": ACADEMIC_TEXT, "mode": mode, "level": level},
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["document_id"]
    assert data["mode"] == mode
    assert data["intensity"] == {1: "light", 2: "moderate", 3: "heavy", 4: "ultra"}[level]
    assert data["rewritten_text"] == data["rewritten"]
    assert data["analysis"]["before"]["word_count"] > 0
    assert data["analysis"]["after"]["word_count"] == data["rewritten_stats"]["word_count"]
    assert isinstance(data["analysis"]["changed_sentences"], int)
    assert isinstance(data["analysis"]["preserved_entities"], list)
    assert isinstance(data["analysis"]["warnings"], list)
    assert mock_llm.called
    # Verify mode & intensity reached the LLM prompt payload
    user_prompt = mock_llm.call_args_list[0].args[1]
    assert f'"mode": "{mode}"' in user_prompt


def test_intensity_string_enum_accepted(client):
    rewritten = (
        "Teams working remotely depend on clear design documents to align work across time zones. "
        "Vague specs force engineers to guess edge cases and redo interfaces. "
        "Concrete examples, explicit failure modes, and solid benchmarks prevent wasted review cycles."
    )
    with patch("rewriter.TextRewriter._call_llm", return_value=rewritten):
        resp = client.post(
            "/api/rewrite",
            json={"text": SHORT_ESSAY, "mode": "academic", "intensity": "ultra"},
        )
    assert resp.status_code == 200
    assert resp.json()["intensity"] == "ultra"


def test_document_types_technical_long_and_markdown(client):
    for sample_text, is_md in [
        (TECHNICAL_TEXT, False),
        (LONG_ARTICLE, False),
        (MARKDOWN_DOC, True),
    ]:
        with patch("rewriter.TextRewriter._call_llm", side_effect=lambda sys_p, usr_p, **kw: sample_text if not is_md else "The **Gateway Proxy** processed 12,400 requests per second during March 2025 without dropping active client connections or timing out upstream workers.\n\nRead the [runbook](MDTOK0X) and check MDTOK1X before scaling cluster capacity.\n\nTalk to Dr. Patel about schema changes on Friday morning prior to release."):
            resp = client.post("/api/rewrite", json={"text": sample_text, "mode": "standard", "level": 3, "preserve_markdown": is_md})
        assert resp.status_code == 200
        data = resp.json()
        assert data["is_markdown"] is is_md
        if is_md:
            assert "# Quarterly Latency Report" in data["rewritten_text"]
            assert "| Auth API | 18 ms | 0.01% |" in data["rewritten_text"]
            assert "https://example.com/ops/runbook-long-url-path" in data["rewritten_text"]


def test_streaming_sentence_and_async_endpoints(client):
    rewritten = (
        "Remote engineers need clear design docs to coordinate work across time zones. "
        "When specs lack detail, developers spend days guessing edge cases and redoing interfaces. "
        "Concrete benchmarks, failure modes, and examples save hours of review."
    )
    with patch("rewriter.TextRewriter._call_llm", return_value=rewritten):
        stream_resp = client.post("/api/rewrite/stream", json={"text": SHORT_ESSAY, "mode": "fluency", "level": 4})
    assert stream_resp.status_code == 200
    events = [json.loads(line) for line in stream_resp.text.strip().splitlines() if line.strip()]
    assert any(e.get("type") == "progress" for e in events)
    complete_events = [e for e in events if e.get("type") == "complete"]
    assert len(complete_events) == 1
    assert complete_events[0]["data"]["intensity"] == "ultra"

    # Single-sentence alternatives endpoint
    with patch("rewriter.TextRewriter._call_llm", return_value='["Remote developers depend on written specs to stay aligned.", "Written design docs keep distributed teams synchronized."]'):
        sent_resp = client.post(
            "/api/rewrite/sentence",
            json={
                "sentence": "Remote engineering teams rely on written design documents to coordinate complex work across time zones.",
                "mode": "standard",
                "level": 2,
                "count": 2,
            },
        )
    assert sent_resp.status_code == 200
    assert len(sent_resp.json()["alternatives"]) == 2

    # Analyze-pair synchronization endpoint
    pair_resp = client.post(
        "/api/analyze-pair",
        json={"original_text": SHORT_ESSAY, "rewritten_text": rewritten, "mode": "fluency", "level": 4},
    )
    assert pair_resp.status_code == 200
    pair_data = pair_resp.json()
    assert pair_data["analysis"]["after"]["word_count"] == pair_data["rewritten_stats"]["word_count"]
    assert pair_data["analysis"]["changed_sentences"] >= 1

    # Cancel endpoint
    cancel_resp = client.post("/api/rewrite/jobs/test-job-123/cancel")
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"


def test_cloakwriter_prompts_24_combinations_and_temperatures():
    from prompts.cloakwriter_prompts import (
        MODES,
        LEVELS,
        RECOMMENDED_TEMPERATURES,
        build_system_prompt,
        build_messages,
        build_review_messages,
        get_recommended_temperature,
    )

    seen_prompts = set()
    for mode in ("standard", "fluency", "natural", "professional", "academic", "creative"):
        for level in ("light", "balanced", "advanced", "ultra"):
            sys_prompt = build_system_prompt(mode=mode, level=level)
            assert f"Mode — {mode}" in sys_prompt
            assert f"Level — {level}" in sys_prompt
            seen_prompts.add(sys_prompt)

            msgs = build_messages(
                text=SHORT_ESSAY,
                mode=mode,
                level=level,
                audience="General readers",
                protected_phrases=["Nepal", "Butwal"],
                style_sample="Keep sentences direct.",
            )
            assert len(msgs) == 2
            assert msgs[0]["role"] == "system"
            user_payload = json.loads(msgs[1]["content"])
            assert user_payload["protected_phrases"] == ["Nepal", "Butwal"]
            assert user_payload["audience"] == "General readers"

            rev_msgs = build_review_messages(
                text=SHORT_ESSAY,
                candidate=SHORT_ESSAY,
                mode=mode,
                level=level,
            )
            assert "Review the candidate" in rev_msgs[0]["content"]
            assert json.loads(rev_msgs[1]["content"])["candidate"] == SHORT_ESSAY

    assert len(seen_prompts) == 24
    assert len(MODES) == 6
    assert len(LEVELS) == 4

    # Verify exact temperature calibration table
    assert get_recommended_temperature("standard", 4) == RECOMMENDED_TEMPERATURES["standard"]["ultra"] == 0.6
    assert get_recommended_temperature("creative", 4) == RECOMMENDED_TEMPERATURES["creative"]["ultra"] == 0.9
    assert get_recommended_temperature("academic", 1) == RECOMMENDED_TEMPERATURES["academic"]["light"] == 0.2
    assert get_recommended_temperature("natural", 3) == RECOMMENDED_TEMPERATURES["natural"]["advanced"] == 0.7

    # Invalid mode/level rejected
    with pytest.raises(ValueError):
        build_system_prompt(mode="nonexistent", level="ultra")
    with pytest.raises(ValueError):
        build_system_prompt(mode="academic", level="invalid")
    with pytest.raises(ValueError):
        build_messages(text="", mode="academic", level="ultra")


def test_cloakwriter_v3_72_combinations_and_short_essay_format(client):
    from prompts.cloakwriter_prompts import (
        ACADEMIC_SYSTEM_PROMPT,
        EDITORIAL,
        SHORT_ESSAY as CW_SHORT_ESSAY,
        SOCIAL,
        build_messages,
        build_system_prompt,
        matches_short_essay,
    )
    from prompts import build_rewrite_prompt

    seen = set()
    for mode in ("standard", "fluency", "natural", "professional", "academic", "creative"):
        for level in ("light", "balanced", "advanced", "ultra"):
            for fmt, kwargs in (
                ("original", {"short_essay": False, "social_post": False}),
                ("short_essay", {"short_essay": True, "social_post": False}),
                ("social_post", {"short_essay": False, "social_post": True}),
            ):
                sp = build_system_prompt(mode=mode, level=level, **kwargs)
                if mode == "academic":
                    assert ACADEMIC_SYSTEM_PROMPT in sp
                else:
                    assert EDITORIAL in sp
                if fmt == "short_essay":
                    assert CW_SHORT_ESSAY in sp
                elif fmt == "social_post":
                    assert SOCIAL in sp
                seen.add((mode, level, fmt, sp))
                msgs = build_messages(text=SHORT_ESSAY, mode=mode, level=level, **kwargs)
                assert msgs[0]["content"] == sp

    assert len(seen) == 72

    # Ensure build_rewrite_prompt uses ACADEMIC_SYSTEM_PROMPT verbatim without duplicating _BASE_SYSTEM
    acad_sys, _ = build_rewrite_prompt(ACADEMIC_TEXT, RewriteMode.ACADEMIC, RewriteLevel.HEAVY)
    assert ACADEMIC_SYSTEM_PROMPT in acad_sys
    assert "PHASE 1 — CONTENT ANALYSIS" not in acad_sys
    assert "8. UNIVERSAL SUBJECT ADAPTATION" in acad_sys

    with pytest.raises(ValueError):
        build_system_prompt(mode="natural", level="ultra", short_essay=True, social_post=True)

    butwal_source = (
        "Butwal is a lovely and growing city in Nepal's Lumbini Province's Rupandehi District. "
        "It serves as a doorway between the Terai and the hilly areas and is located close to the base of the Chure Hills. "
        "The city serves as a center for industry, trade, education, and transportation. "
        "People travel to Butwal from all over Nepal in search of employment, education, and business possibilities. "
        "They can find schools, colleges, hospitals, shopping malls, hotels, and markets. "
        "Particularly well-known locations include Golpark, Amarpath, and Traffic Chowk. "
        "Butwal attracts tourists with its natural beauty. The Tinau River flows through the city, "
        "which is surrounded by verdant hills, rivers, and scenery. Families frequently congregate along the riverbanks "
        "and at other locations including Manimukunda Sen Park, Siddhababa Temple, and Hill Park."
    )
    butwal_essay = (
        "# Butwal, Nepal: An Essay\n\n"
        "Butwal is a growing city in Rupandehi District, in Nepal's Lumbini Province. "
        "It lies at the foot of the Chure Hills, where the Terai plains meet the hills.\n\n"
        "People come to Butwal from across Nepal to study, find work or start a business. "
        "The city is a centre for trade, industry, education and transport. "
        "It has schools, colleges, hospitals, shopping centres, hotels and markets. "
        "Traffic Chowk, Amarpath and Golpark are among its best-known areas.\n\n"
        "The Tinau River flows through Butwal, and green hills surround the city. "
        "Families often spend time along the riverbanks. "
        "Other popular places to visit include Manimukunda Sen Park, Siddhababa Temple and Hill Park."
    )
    assert matches_short_essay(butwal_essay) is True
    assert matches_short_essay("Plain text without H1 heading.") is False
    assert matches_short_essay("# Heading\n\nOnly one body paragraph.") is False

    # End-to-end /api/rewrite with short_essay=True
    with patch("rewriter.TextRewriter._call_llm", return_value=butwal_essay) as mock_llm:
        resp = client.post(
            "/api/rewrite",
            json={"text": butwal_source, "mode": "natural", "level": 4, "short_essay": True},
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["output_format"] == "short_essay"
    assert data["short_essay_valid"] is True
    assert data["is_markdown"] is True
    assert data["rewritten_text"].startswith("# Butwal, Nepal: An Essay\n\n")
    assert "Short Essay" in mock_llm.call_args_list[0].args[0]

    # Mutual exclusion rejected cleanly
    bad_resp = client.post(
        "/api/rewrite",
        json={"text": butwal_source, "mode": "natural", "level": 4, "short_essay": True, "social_post": True},
    )
    assert bad_resp.status_code == 422


def test_cloakwriter_v5_engine_and_separate_scores(client):
    from prompts.cloakwriter_v5 import (
        CLOAKWRITER_MASTER_PROMPT,
        DEFAULT_SETTINGS,
        EDITING_LEVELS,
        EDITORIAL_REVIEW_PROMPT,
        WRITING_MODES,
        build_editorial_review_messages,
        build_humanizer_messages,
        detect_content_type,
    )
    from prompts import build_naturalness_polish_prompt, build_rewrite_prompt

    assert DEFAULT_SETTINGS["mode"] == "natural"
    assert DEFAULT_SETTINGS["level"] == "ultra"
    assert DEFAULT_SETTINGS["temperature"] == 0.7
    assert DEFAULT_SETTINGS["top_p"] == 1.0
    assert DEFAULT_SETTINGS["max_retries"] == 2
    assert DEFAULT_SETTINGS["forced_word_replacement"] is False

    seen = set()
    for mode in WRITING_MODES:
        for level in EDITING_LEVELS:
            msgs = build_humanizer_messages(
                text=SHORT_ESSAY,
                mode=mode,
                level=level,
                writing_sample="Short direct prose.",
                protected_keywords=["edge cases"],
            )
            assert msgs[0]["role"] == "system"
            assert CLOAKWRITER_MASTER_PROMPT in msgs[0]["content"]
            payload = json.loads(msgs[1]["content"])
            assert payload["protected_keywords"] == ["edge cases"]
            assert payload["content_type"]
            seen.add(msgs[0]["content"])
    assert len(seen) == 24

    review_msgs = build_editorial_review_messages(SHORT_ESSAY, SHORT_ESSAY, mode="natural", level="ultra")
    assert EDITORIAL_REVIEW_PROMPT in review_msgs[0]["content"]
    assert json.loads(review_msgs[1]["content"])["original"] == SHORT_ESSAY

    with pytest.raises(ValueError):
        build_humanizer_messages("   ", mode="natural", level="ultra")
    with pytest.raises(ValueError):
        build_humanizer_messages(SHORT_ESSAY, mode="bad", level="ultra")
    with pytest.raises(ValueError):
        build_humanizer_messages(SHORT_ESSAY, mode="natural", level="bad")

    assert detect_content_type("Hello") == "single_word"
    assert detect_content_type("Abstract\nThe study applies a new methodology. References [1].") == "research_paper"
    assert detect_content_type("Dear Team,\nPlease review the draft.\nBest regards,\nSam") == "email"
    assert detect_content_type(TECHNICAL_TEXT) == "technical_documentation"

    # build_rewrite_prompt & build_naturalness_polish_prompt wire V5 for Ultra/Paraphrase
    sys_v5, usr_v5 = build_rewrite_prompt(SHORT_ESSAY, RewriteMode.NATURAL, RewriteLevel.ULTRA)
    assert CLOAKWRITER_MASTER_PROMPT in sys_v5
    assert '"content_type":' in usr_v5
    rev_v5, _ = build_naturalness_polish_prompt(SHORT_ESSAY, SHORT_ESSAY, RewriteMode.NATURAL, RewriteLevel.ULTRA)
    assert EDITORIAL_REVIEW_PROMPT in rev_v5

    # Separate paraphrasing_depth and factual_preservation scores
    same_val = validate_paragraphs_and_document(NAMES_AND_STATS_TEXT, NAMES_AND_STATS_TEXT, level=RewriteLevel.ULTRA)
    assert same_val["paraphrasing_depth"] == 0.0
    assert same_val["factual_preservation"] == 100.0

    deep_rewrite = (
        "Backed by $4.2 million over three years, a clinical study reported by Dr. Elena Rostova saw 68% of its 1,250 "
        "subjects lower blood pressure by 12.5 mmHg within 16 weeks. "
        "Following the March 14, 2025 briefing covering patients across Boston and Zurich, the World Health Organization "
        "referenced those clinical results."
    )
    deep_val = validate_paragraphs_and_document(NAMES_AND_STATS_TEXT, deep_rewrite, level=RewriteLevel.ULTRA)
    assert deep_val["paraphrasing_depth"] > 20.0
    assert deep_val["factual_preservation"] >= 85.0

    with patch("rewriter.TextRewriter._call_llm", return_value=deep_rewrite):
        resp = client.post("/api/rewrite", json={"text": NAMES_AND_STATS_TEXT, "mode": "natural", "level": 4})
    assert resp.status_code == 200
    analysis = resp.json()["analysis"]
    assert analysis["paraphrasing_depth"] > 20.0
    assert analysis["factual_preservation"] >= 85.0
    assert analysis["content_type"]



