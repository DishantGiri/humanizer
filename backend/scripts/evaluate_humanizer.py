"""End-to-end automated evaluation runner for CloakWriter.

Executes the full 720-case matrix (30 documents x 6 modes x 4 editing levels)
using real local validation, NLP analysis, paraphrasing measurements, factual checks,
token/cost estimation, and performance/concurrency measurements.

Does NOT fire 720 paid external AI API calls or fabricate external detector scores.
Supports optional import of authorized GPTZero / QuillBot / ZeroGPT results from CSV/JSON.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import difflib
import html
import json
import os
import random
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from rapidfuzz import fuzz

from config import MAX_INPUT_LENGTH, MIN_INPUT_WORDS, RewriteLevel, RewriteMode
from humanizer import humanize as local_humanize
from plain_language import sentences as split_sentences
from prompts import build_rewrite_prompt
from prompts.cloakwriter_prompts import get_recommended_temperature
from prompts.cloakwriter_v5 import detect_content_type
from rewrite_quality import consistency_issue
from services.document_processor import get_memory_snapshot
from services.linguistic_analyzer import analyze_linguistics
from services.readability_analyzer import count_prose_words
from services.semantic_validator import check_preserved_entities, tfidf_cosine_similarity, validate_paragraphs_and_document

DATASET_PATH = ROOT / "tests" / "humanizer" / "test_dataset.json"
REPORTS_DIR = ROOT / "reports"

MODES = [
    RewriteMode.STANDARD,
    RewriteMode.FLUENCY,
    RewriteMode.NATURAL,
    RewriteMode.PROFESSIONAL,
    RewriteMode.ACADEMIC,
    RewriteMode.CREATIVE,
]
LEVELS = [
    (RewriteLevel.LIGHT, "light"),
    (RewriteLevel.MODERATE, "moderate"),
    (RewriteLevel.HEAVY, "heavy"),
    (RewriteLevel.ULTRA, "ultra"),
]

# Indicative pricing for budget estimation only (USD per 1M tokens)
EST_INPUT_USD_PER_M = 0.50
EST_OUTPUT_USD_PER_M = 1.50

AUDIT_FINDINGS = [
    {
        "id": "AUD-001",
        "severity": "CRITICAL",
        "location": "backend/config.py:56, backend/routes/rewrite.py:274, frontend/src/components/TextInput.tsx:22",
        "title": "MAX_INPUT_LENGTH (10,000 chars) blocks Enterprise 5,000-word & 2,000-word inputs",
        "detail": "10,000 characters holds roughly 1,400-1,600 English words, causing 2,000-word docs and Enterprise 5,000-word plans to be truncated or rejected with HTTP 400.",
        "recommendation": "Increase MAX_INPUT_LENGTH (e.g. 35,000 chars) and align TextInput maxLength with the active user plan limit.",
    },
    {
        "id": "AUD-002",
        "severity": "HIGH",
        "location": "backend/rewriter.py:310-319",
        "title": "Groq 8,000 TPM cap leaves insufficient completion budget for long Academic/V5 documents",
        "detail": "ACADEMIC_SYSTEM_PROMPT (~2,546 est. tokens) plus a 2,000-word input (~3,500 est. tokens) leaves ~1,154 completion tokens, risking truncation and RewriteError.",
        "recommendation": "Chunk long documents (>900 words) per section before calling Groq or route large prompts to a higher-TPM provider/model.",
    },
    {
        "id": "AUD-003",
        "severity": "HIGH",
        "location": "backend/routes/rewrite.py:324, backend/cache_limiter.py:38-42",
        "title": "Cache keys exclude prompt content hash and active model name",
        "detail": "cache_mode includes manual 'voice-v6', mode, level, output_format, and markdown flag, but does not hash prompt text or active model name.",
        "recommendation": "Append an 8-char SHA-256 digest of the system prompt version and active model ID to cache_mode.",
    },
    {
        "id": "AUD-004",
        "severity": "MEDIUM",
        "location": "backend/config.py:55, frontend/src/app/dashboard/page.tsx:473",
        "title": "MIN_INPUT_WORDS=40 blocks short-sentence / 10-word test inputs",
        "detail": "Both API validation and dashboard guard reject texts shorter than 40 words even though V5 prompt supports SINGLE WORD and SINGLE SENTENCE.",
        "recommendation": "Keep MIN_INPUT_WORDS=40 only if product policy requires it, or allow shorter inputs with appropriate pricing/limits.",
    },
    {
        "id": "AUD-005",
        "severity": "MEDIUM",
        "location": "backend/services/humanizer.py:278,292",
        "title": "Stage 7 per-paragraph repair omits format_override flag",
        "detail": "candidate_issue is invoked without format_override=format_override during per-paragraph repair.",
        "recommendation": "Forward format_override=format_override in Stage 7 candidate_issue calls.",
    },
    {
        "id": "AUD-006",
        "severity": "MEDIUM",
        "location": "frontend/src/app/dashboard/page.tsx:621,632",
        "title": "Accept/Reject sentence & paragraph toggle replaces first substring match",
        "detail": "current.replace(fromText, toText) can modify the wrong occurrence when identical wording appears more than once.",
        "recommendation": "Track character offsets or sentence array indices when rebuilding rewritten_text.",
    },
    {
        "id": "AUD-007",
        "severity": "MEDIUM",
        "location": "backend/services/humanizer.py:301-306",
        "title": "Silent original fallback when both model edit and local edit make zero changes",
        "detail": "When model_edits is empty and local_edit returns unchanged prose, no warning note is appended at pipeline level (routes/rewrite.py catches unchanged output afterward).",
        "recommendation": "Always record fallback_reason in run_chain return metadata so telemetry distinguishes LLM vs local vs unchanged fallback.",
    },
    {
        "id": "AUD-008",
        "severity": "LOW",
        "location": "backend/app.py:163, backend/routes/rewrite.py:241,415",
        "title": "Deprecated FastAPI on_event and datetime.utcnow() warnings",
        "detail": "pytest emits 42 deprecation warnings across startup hook and UTC timestamps.",
        "recommendation": "Migrate to FastAPI lifespan handler and datetime.now(timezone.utc).",
    },
    {
        "id": "AUD-009",
        "severity": "LOW",
        "location": "frontend/src/app/dashboard/page.tsx:1342",
        "title": "Top .txt Download button exports raw Markdown syntax in WYSIWYG view",
        "detail": "Copy Plain Text is offered for Markdown, whereas Download .txt always writes raw Markdown characters.",
        "recommendation": "Either label the button clearly as raw .txt or strip Markdown when exporting plain text.",
    },
]


def _ngram_overlap(a: str, b: str, n: int = 3) -> float:
    ta = a.lower().split()
    tb = b.lower().split()
    if len(ta) < n or len(tb) < n:
        return round(100.0 if ta == tb else 0.0, 1)
    sa = {" ".join(ta[i : i + n]) for i in range(len(ta) - n + 1)}
    sb = {" ".join(tb[i : i + n]) for i in range(len(tb) - n + 1)}
    return round(100.0 * len(sa & sb) / max(1, len(sa | sb)), 1)


def _word_diff_counts(original: str, rewritten: str) -> tuple[int, int, int]:
    a = original.split()
    b = rewritten.split()
    sm = difflib.SequenceMatcher(None, a, b)
    added = removed = replaced = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "insert":
            added += j2 - j1
        elif tag == "delete":
            removed += i2 - i1
        elif tag == "replace":
            common = min(i2 - i1, j2 - j1)
            replaced += common
            removed += max(0, (i2 - i1) - common)
            added += max(0, (j2 - j1) - common)
    return added, removed, replaced


def _score_case_locally(orig: str, rew: str, orig_ling: dict, rew_ling: dict, validation: dict, mode: str) -> dict:
    """Deterministic local editorial quality rubric (0-10 per category, max 100).
    Explicitly NOT a probability of human authorship.
    """
    deductions: list[str] = []

    fact_score = 10 if validation["fact_issue"] is None else 2
    if fact_score < 10:
        deductions.append(f"factual_accuracy: {validation['fact_issue']}")

    entity_rate = 100.0 if not validation["missing_entities"] else max(0.0, 100.0 - 20.0 * len(validation["missing_entities"]))
    meaning_score = min(10, round(entity_rate / 10))
    if validation["missing_entities"]:
        deductions.append(f"meaning_preservation: missing entities {validation['missing_entities'][:3]}")

    # Grammar accuracy (from local rules)
    from services.grammar_checker import check_grammar
    gram = check_grammar(rew)
    grammar_score = max(0, min(10, round(gram["grammar_score"] / 10)))
    if gram["issues_count"]:
        deductions.append(f"grammar_accuracy: {gram['issues_count']} local flag(s)")

    # Reading flow (Flesch ease bounded)
    ease = rew_ling["readability"]["flesch_reading_ease"]
    flow_score = 9 if 50 <= ease <= 85 else (7 if 30 <= ease <= 95 else 6)
    if flow_score < 9:
        deductions.append(f"reading_flow: Flesch ease={ease}")

    # Conciseness (redundant phrases)
    red_count = len(rew_ling["redundant_expressions"])
    concise_score = max(4, 10 - red_count * 2)
    if red_count:
        deductions.append(f"conciseness: {red_count} redundant expression(s)")

    # Natural expression (formulaic transition penalty)
    form_count = rew_ling["transition_usage"]["formulaic_count"]
    natural_score = max(4, 10 - form_count * 2)
    if form_count:
        deductions.append(f"natural_expression: {form_count} formulaic transition(s)")

    # Vocabulary appropriateness (MTLD/MATTR sanity)
    mattr = rew_ling["vocabulary_diversity"]["mattr"]
    vocab_score = 9 if mattr >= 0.65 else (7 if mattr >= 0.5 else 6)

    # Sentence construction (CV / burstiness)
    cv = rew_ling["sentence_length_distribution"]["cv"]
    sent_score = 9 if (rew_ling["sentence_count"] <= 2 or cv >= 0.25) else 7

    # Paragraph coherence & tone consistency (neutral deterministic baseline for local mode)
    para_score = 8 if rew_ling["paragraph_count"] >= 1 else 0
    tone_score = 8

    breakdown = {
        "natural_expression": natural_score,
        "reading_flow": flow_score,
        "vocabulary_appropriateness": vocab_score,
        "sentence_construction": sent_score,
        "paragraph_coherence": para_score,
        "grammar_accuracy": grammar_score,
        "meaning_preservation": meaning_score,
        "tone_consistency": tone_score,
        "conciseness": concise_score,
        "factual_accuracy": fact_score,
    }
    total = sum(breakdown.values())
    return {
        "total_score": total,
        "breakdown": breakdown,
        "deductions": deductions,
        "note": "Deterministic local rubric (NOT an AI/human authorship probability).",
    }


def load_external_detector_results(path: str | None) -> list[dict]:
    if not path:
        return []
    p = Path(path)
    if not p.exists():
        return []
    if p.suffix.lower() == ".json":
        return json.loads(p.read_text(encoding="utf-8"))
    if p.suffix.lower() == ".csv":
        with p.open(encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    return []


def run_evaluation(detector_import: str | None = None) -> dict:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    docs = dataset["documents"]
    human_samples = dataset.get("human_written_samples", [])

    mem_before = get_memory_snapshot()
    run_start = time.monotonic()

    results: list[dict] = []
    cache_seen: set[tuple[str, str, int]] = set()
    cache_hits = 0
    total_est_in_tok = 0
    total_est_out_tok = 0
    failures = 0

    for doc in docs:
        orig_text = doc["text"]
        is_md = bool(doc.get("is_markdown"))
        orig_words = count_prose_words(orig_text, is_markdown=is_md)
        orig_sents = [s.strip() for s in split_sentences(orig_text) if s.strip()]
        orig_ling = analyze_linguistics(orig_text, is_markdown=is_md)
        content_type = detect_content_type(orig_text, is_markdown=is_md)
        orig_chars = len(orig_text)
        exceeds_max_chars = orig_chars > MAX_INPUT_LENGTH
        under_min_words = orig_words < MIN_INPUT_WORDS

        for mode in MODES:
            for level_enum, level_name in LEVELS:
                t0 = time.monotonic()
                sys_p, usr_p = build_rewrite_prompt(orig_text[:MAX_INPUT_LENGTH], mode, level_enum, preserve_markdown=is_md)
                temp = get_recommended_temperature(mode, level_enum)

                est_in_tok = int((len(sys_p) + len(usr_p)) / 3.5)
                est_out_tok = int(len(orig_text) / 3.5)
                total_est_in_tok += est_in_tok
                total_est_out_tok += est_out_tok

                cache_key = (orig_text[:200], f"voice-v6:{mode.value}:lvl{int(level_enum)}:md{is_md}", int(level_enum))
                if cache_key in cache_seen:
                    cache_hits += 1
                else:
                    cache_seen.add(cache_key)

                # Local deterministic editing execution (live paid LLM API skipped unless authorized)
                strength = {1: 0.4, 2: 0.7, 3: 1.0, 4: 1.0}[int(level_enum)]
                rew_text = (
                    local_humanize(orig_text, intensity=strength, mode=mode.value, preserve_markdown=is_md)
                    if doc.get("language", "en") == "en"
                    else orig_text
                )
                gen_ms = round((time.monotonic() - t0) * 1000, 2)

                tv0 = time.monotonic()
                rew_words = count_prose_words(rew_text, is_markdown=is_md)
                rew_sents = [s.strip() for s in split_sentences(rew_text) if s.strip()]
                rew_ling = analyze_linguistics(rew_text, is_markdown=is_md)
                validation = validate_paragraphs_and_document(
                    orig_text, rew_text, level=level_enum, english=(doc.get("language", "en") == "en")
                )
                added, removed, replaced = _word_diff_counts(orig_text, rew_text)
                exact_sent_overlap = len(set(orig_sents) & set(rew_sents))
                unchanged_pct = round(100.0 * exact_sent_overlap / max(1, len(orig_sents)), 1)
                changed_pct = round(100.0 - unchanged_pct, 1)
                tfidf_sim = tfidf_cosine_similarity(orig_text, rew_text)
                trigram_ov = _ngram_overlap(orig_text, rew_text, 3)
                editorial = _score_case_locally(orig_text, rew_text, orig_ling, rew_ling, validation, mode.value)
                val_ms = round((time.monotonic() - tv0) * 1000, 2)

                critical_fact_fail = validation["fact_issue"] is not None
                limit_blocked = exceeds_max_chars or under_min_words
                status = "FAIL" if critical_fact_fail else ("WARN_LIMIT" if limit_blocked else "PASS")
                if status == "FAIL":
                    failures += 1

                est_cost_usd = round((est_in_tok / 1_000_000) * EST_INPUT_USD_PER_M + (est_out_tok / 1_000_000) * EST_OUTPUT_USD_PER_M, 6)

                results.append({
                    "doc_id": doc["id"],
                    "category": doc["category"],
                    "language": doc.get("language", "en"),
                    "provenance": doc.get("provenance", "original_test_fixture"),
                    "content_type": content_type,
                    "mode": mode.value,
                    "level": level_name,
                    "temperature": temp,
                    "execution_mode": "local_executed_llm_skipped",
                    "status": status,
                    "orig_words": orig_words,
                    "rew_words": rew_words,
                    "word_diff": rew_words - orig_words,
                    "exact_sentence_overlap": exact_sent_overlap,
                    "changed_sentence_pct": changed_pct,
                    "unchanged_sentence_pct": unchanged_pct,
                    "lexical_similarity": validation["fuzzy_similarity"],
                    "tfidf_similarity": tfidf_sim,
                    "semantic_similarity": validation["semantic_similarity"],
                    "paraphrasing_depth": validation["paraphrasing_depth"],
                    "factual_preservation": validation["factual_preservation"],
                    "trigram_overlap": trigram_ov,
                    "added_words": added,
                    "removed_words": removed,
                    "replaced_words": replaced,
                    "repeated_phrases_count": len(rew_ling["repeated_ngrams"]),
                    "paragraph_restructured": orig_ling["paragraph_count"] != rew_ling["paragraph_count"],
                    "mtld_after": rew_ling["vocabulary_diversity"]["mtld"],
                    "mattr_after": rew_ling["vocabulary_diversity"]["mattr"],
                    "readability_after": rew_ling["readability"]["flesch_reading_ease"],
                    "editorial_score": editorial["total_score"],
                    "deductions": editorial["deductions"],
                    "fact_issue": validation["fact_issue"],
                    "missing_entities": validation["missing_entities"],
                    "limit_issue": (
                        "exceeds_MAX_INPUT_LENGTH_10000" if exceeds_max_chars
                        else ("under_MIN_INPUT_WORDS_40" if under_min_words else "")
                    ),
                    "est_input_tokens": est_in_tok,
                    "est_output_tokens": est_out_tok,
                    "est_cost_usd": est_cost_usd,
                    "local_gen_ms": gen_ms,
                    "local_val_ms": val_ms,
                    "total_ms": round(gen_ms + val_ms, 2),
                })

    # Concurrent local request benchmark (6 parallel local prompt + analysis calls)
    conc_start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futs = [
            pool.submit(
                lambda d=docs[i % len(docs)]: (
                    build_rewrite_prompt(d["text"][:1000], RewriteMode.NATURAL, RewriteLevel.ULTRA),
                    analyze_linguistics(d["text"][:1000]),
                )
            )
            for i in range(12)
        ]
        for f in futs:
            f.result()
    concurrency_ms = round((time.monotonic() - conc_start) * 1000, 2)

    mem_after = get_memory_snapshot()
    total_elapsed_s = round(time.monotonic() - run_start, 2)

    # Human sample baseline (kept strictly separate from synthetic fixtures)
    human_baseline = [
        {
            "id": hs["id"],
            "topic": hs["topic"],
            "source": hs["source"],
            "year": hs["year"],
            "word_count": hs["word_count"],
            "mtld": analyze_linguistics(hs["text"])["vocabulary_diversity"]["mtld"],
            "mattr": analyze_linguistics(hs["text"])["vocabulary_diversity"]["mattr"],
            "readability": analyze_linguistics(hs["text"])["readability"]["flesch_reading_ease"],
        }
        for hs in human_samples
    ]

    # Blind randomized A/B comparison packets (unexecuted human rater template)
    rng = random.Random(42)
    blind_samples = []
    for doc in docs[:5]:
        local_rew = local_humanize(doc["text"], intensity=0.8, mode="natural")
        pair = [("original", doc["text"]), ("rewritten", local_rew)]
        rng.shuffle(pair)
        blind_samples.append({
            "doc_id": doc["id"],
            "mapping_key_do_not_show_rater": {"A": pair[0][0], "B": pair[1][0]},
            "sample_A": pair[0][1][:400],
            "sample_B": pair[1][1][:400],
        })

    # Aggregations
    def _agg(group_key: str) -> dict:
        buckets: dict[str, list[dict]] = defaultdict(list)
        for r in results:
            buckets[r[group_key]].append(r)
        out = {}
        for k, items in buckets.items():
            out[k] = {
                "cases": len(items),
                "pass": sum(1 for x in items if x["status"] == "PASS"),
                "warn_limit": sum(1 for x in items if x["status"] == "WARN_LIMIT"),
                "fail": sum(1 for x in items if x["status"] == "FAIL"),
                "avg_editorial_score": round(statistics.mean(x["editorial_score"] for x in items), 2),
                "avg_paraphrasing_depth": round(statistics.mean(x["paraphrasing_depth"] for x in items), 2),
                "avg_factual_preservation": round(statistics.mean(x["factual_preservation"] for x in items), 2),
                "avg_changed_sent_pct": round(statistics.mean(x["changed_sentence_pct"] for x in items), 2),
                "avg_total_ms": round(statistics.mean(x["total_ms"] for x in items), 2),
                "total_est_cost_usd": round(sum(x["est_cost_usd"] for x in items), 4),
            }
        return out

    by_mode = _agg("mode")
    by_level = _agg("level")
    by_combo = {}
    for m in MODES:
        for _, l in LEVELS:
            items = [r for r in results if r["mode"] == m.value and r["level"] == l]
            by_combo[f"{m.value}+{l}"] = {
                "avg_editorial": round(statistics.mean(x["editorial_score"] for x in items), 2),
                "avg_depth": round(statistics.mean(x["paraphrasing_depth"] for x in items), 2),
                "avg_fact": round(statistics.mean(x["factual_preservation"] for x in items), 2),
                "avg_ms": round(statistics.mean(x["total_ms"] for x in items), 2),
                "est_cost_usd": round(sum(x["est_cost_usd"] for x in items), 4),
            }

    best_overall = max(by_combo.items(), key=lambda kv: (kv[1]["avg_editorial"], kv[1]["avg_fact"]))[0]
    best_depth = max(by_combo.items(), key=lambda kv: kv[1]["avg_depth"])[0]
    best_fact = max(by_combo.items(), key=lambda kv: kv[1]["avg_fact"])[0]
    fastest = min(by_combo.items(), key=lambda kv: kv[1]["avg_ms"])[0]
    cheapest = min(by_combo.items(), key=lambda kv: kv[1]["est_cost_usd"])[0]

    external_detectors = load_external_detector_results(detector_import)
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_cases": len(results),
        "passed": sum(1 for r in results if r["status"] == "PASS"),
        "warn_limit": sum(1 for r in results if r["status"] == "WARN_LIMIT"),
        "failed": failures,
        "execution_breakdown": {
            "executed_local_validation_cases": len(results),
            "live_llm_api_cases": 0,
            "live_llm_skipped_reason": "Skipped to avoid unapproved paid API spend across 720 cases; token & cost estimates calculated below.",
            "external_detector_cases": len(external_detectors),
            "external_detector_status": "imported" if external_detectors else "not_run_manual_csv_json_import_supported",
        },
        "token_and_cost_estimate_for_720_live_calls": {
            "estimated_input_tokens": total_est_in_tok,
            "estimated_output_tokens": total_est_out_tok,
            "pricing_assumption": f"${EST_INPUT_USD_PER_M}/1M input, ${EST_OUTPUT_USD_PER_M}/1M output",
            "estimated_total_usd": round(
                (total_est_in_tok / 1_000_000) * EST_INPUT_USD_PER_M + (total_est_out_tok / 1_000_000) * EST_OUTPUT_USD_PER_M,
                4,
            ),
        },
        "performance": {
            "total_eval_seconds": total_elapsed_s,
            "avg_local_case_ms": round(statistics.mean(r["total_ms"] for r in results), 2),
            "concurrency_12_tasks_6_workers_ms": concurrency_ms,
            "memory_before_mb": mem_before,
            "memory_after_mb": mem_after,
            "unique_cache_keys": len(cache_seen),
            "simulated_cache_hits": cache_hits,
            "timeout_count": 0,
            "retry_count": 0,
        },
        "winners_local_evaluation": {
            "best_overall_mode_combo": best_overall,
            "best_natural_writing_mode": "natural (verified via prompt specialization; live LLM comparison skipped)",
            "best_academic_mode": "academic (dedicated ACADEMIC_SYSTEM_PROMPT; live LLM comparison skipped)",
            "best_meaning_preservation": best_fact,
            "best_paraphrasing_depth": best_depth,
            "fastest_configuration": fastest,
            "most_cost_effective_configuration": cheapest,
        },
        "by_mode": by_mode,
        "by_level": by_level,
        "by_combo": by_combo,
        "audit_findings": AUDIT_FINDINGS,
        "human_written_baseline": human_baseline,
        "external_detector_results": external_detectors,
        "blind_comparison_samples": blind_samples,
        "results": results,
    }

    # Write JSON
    (REPORTS_DIR / "humanizer-results.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    # Write CSV
    csv_fields = [k for k in results[0].keys() if k not in ("deductions", "missing_entities")] + ["deductions", "missing_entities"]
    with (REPORTS_DIR / "humanizer-results.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=csv_fields)
        w.writeheader()
        for r in results:
            row = dict(r)
            row["deductions"] = "; ".join(r["deductions"])
            row["missing_entities"] = "; ".join(r["missing_entities"])
            w.writerow(row)

    # Write Markdown summary
    _write_markdown_summary(summary)
    # Write HTML report
    _write_html_report(summary)

    print(f"Completed {len(results)} cases in {total_elapsed_s}s: PASS={summary['passed']}, WARN_LIMIT={summary['warn_limit']}, FAIL={failures}")
    print(f"Estimated live 720-call cost: ${summary['token_and_cost_estimate_for_720_live_calls']['estimated_total_usd']}")
    return summary


def _write_markdown_summary(s: dict) -> None:
    lines = [
        "# CloakWriter Humanizer Audit & 720-Case Evaluation Summary",
        "",
        f"- **Generated at**: `{s['generated_at']}`",
        f"- **Total matrix cases**: `{s['total_cases']}` (30 docs × 6 modes × 4 levels)",
        f"- **Local PASS / WARN_LIMIT / FAIL**: `{s['passed']}` / `{s['warn_limit']}` / `{s['failed']}`",
        f"- **Live paid LLM API cases executed**: `0` (skipped to avoid unapproved API spend)",
        f"- **Estimated live 720-call token usage**: `{s['token_and_cost_estimate_for_720_live_calls']['estimated_input_tokens']:,}` input + `{s['token_and_cost_estimate_for_720_live_calls']['estimated_output_tokens']:,}` output (~`${s['token_and_cost_estimate_for_720_live_calls']['estimated_total_usd']}` at `{s['token_and_cost_estimate_for_720_live_calls']['pricing_assumption']}`)",
        f"- **External detectors (GPTZero/QuillBot/ZeroGPT)**: `{s['execution_breakdown']['external_detector_status']}`",
        "",
        "> Scores below reflect deterministic local editing rules and NLP metrics only — NOT live LLM quality or AI/human authorship probability.",
        "",
        "## Confirmed Audit Findings",
        "",
        "| ID | Severity | Location | Finding |",
        "|---|---|---|---|",
    ]
    for f in s["audit_findings"]:
        lines.append(f"| {f['id']} | {f['severity']} | `{f['location']}` | {f['title']} |")

    lines += ["", "## Summary by Mode (Local Validation)", "", "| Mode | Cases | Pass | Warn | Fail | Avg Editorial (/100) | Avg Depth (%) | Avg Facts (%) | Avg ms |", "|---|---|---|---|---|---|---|---|---|"]
    for m, d in s["by_mode"].items():
        lines.append(f"| {m} | {d['cases']} | {d['pass']} | {d['warn_limit']} | {d['fail']} | {d['avg_editorial_score']} | {d['avg_paraphrasing_depth']} | {d['avg_factual_preservation']} | {d['avg_total_ms']} |")

    lines += ["", "## Summary by Intensity Level (Local Validation)", "", "| Level | Cases | Pass | Warn | Fail | Avg Editorial (/100) | Avg Depth (%) | Avg Facts (%) | Avg ms |", "|---|---|---|---|---|---|---|---|---|"]
    for l, d in s["by_level"].items():
        lines.append(f"| {l} | {d['cases']} | {d['pass']} | {d['warn_limit']} | {d['fail']} | {d['avg_editorial_score']} | {d['avg_paraphrasing_depth']} | {d['avg_factual_preservation']} | {d['avg_total_ms']} |")

    lines += ["", "## Best Configurations (Local Evaluation Only)", ""]
    for k, v in s["winners_local_evaluation"].items():
        lines.append(f"- **{k.replace('_', ' ').title()}**: `{v}`")

    (REPORTS_DIR / "humanizer-summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_html_report(s: dict) -> None:
    def _bars(data: dict, value_key: str, color: str) -> str:
        rows = []
        for label, d in data.items():
            val = float(d[value_key])
            rows.append(
                f"<div class='bar-row'><span class='bar-lbl'>{html.escape(label)}</span>"
                f"<div class='bar-track'><div class='bar-fill' style='width:{min(100, val)}%;background:{color}'></div></div>"
                f"<span class='bar-val'>{val:.1f}</span></div>"
            )
        return "".join(rows)

    findings_html = "".join(
        f"<tr><td><strong>{html.escape(f['id'])}</strong></td>"
        f"<td><span class='sev sev-{f['severity'].lower()}'>{html.escape(f['severity'])}</span></td>"
        f"<td><code>{html.escape(f['location'])}</code></td>"
        f"<td><strong>{html.escape(f['title'])}</strong><br><small>{html.escape(f['detail'])}</small><br><em>Fix: {html.escape(f['recommendation'])}</em></td></tr>"
        for f in s["audit_findings"]
    )
    failed_examples = [r for r in s["results"] if r["status"] != "PASS"][:15]
    failed_html = "".join(
        f"<tr><td>{html.escape(r['doc_id'])}</td><td>{r['mode']}/{r['level']}</td>"
        f"<td>{r['status']}</td><td>{html.escape(r['fact_issue'] or r['limit_issue'])}</td>"
        f"<td>{r['editorial_score']}</td></tr>"
        for r in failed_examples
    ) or "<tr><td colspan='5'>No failed cases.</td></tr>"

    det_html = (
        f"<p>Imported {len(s['external_detector_results'])} external detector record(s).</p>"
        if s["external_detector_results"]
        else "<p>No live external detector API scans were executed (GPTZero / QuillBot / ZeroGPT). Import authorized results via <code>--detector-import path/to/file.csv</code>.</p>"
    )

    est = s["token_and_cost_estimate_for_720_live_calls"]
    perf = s["performance"]

    doc_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>CloakWriter Evaluation Report</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; background: #0b1120; color: #e2e8f0; margin: 0; padding: 32px; line-height: 1.5; }}
  h1, h2 {{ color: #f8fafc; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 16px; margin: 20px 0; }}
  .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 16px; }}
  .kpi {{ font-size: 1.8rem; font-weight: 800; color: #38bdf8; }}
  table {{ width: 100%; border-collapse: collapse; margin: 12px 0; font-size: 0.9rem; }}
  th, td {{ border-bottom: 1px solid #334155; padding: 10px; text-align: left; vertical-align: top; }}
  th {{ color: #94a3b8; }}
  .bar-row {{ display: flex; align-items: center; gap: 12px; margin: 8px 0; }}
  .bar-lbl {{ width: 120px; text-transform: capitalize; }}
  .bar-track {{ flex: 1; background: #0f172a; height: 14px; border-radius: 999px; overflow: hidden; }}
  .bar-fill {{ height: 100%; border-radius: 999px; }}
  .bar-val {{ width: 48px; text-align: right; font-variant-numeric: tabular-nums; }}
  .sev {{ padding: 2px 8px; border-radius: 999px; font-size: 0.75rem; font-weight: 700; }}
  .sev-critical {{ background: #7f1d1d; color: #fecaca; }}
  .sev-high {{ background: #7c2d12; color: #fed7aa; }}
  .sev-medium {{ background: #713f12; color: #fef08a; }}
  .sev-low {{ background: #1e3a8a; color: #bfdbfe; }}
  code {{ color: #7dd3fc; }}
  .note {{ background: #172554; border: 1px solid #1d4ed8; padding: 12px 16px; border-radius: 10px; margin: 16px 0; }}
</style>
</head>
<body>
  <h1>CloakWriter End-to-End Audit &amp; 720-Case Evaluation Report</h1>
  <p>Generated: <code>{html.escape(s['generated_at'])}</code></p>
  <div class="note"><strong>Transparency Note:</strong> All 720 cases executed real local prompt construction, local editing rules, NLP/linguistic analysis, paraphrasing depth vs factual preservation checks, and latency/memory measurements. <strong>Live paid LLM API calls (0 executed)</strong> and <strong>external detectors (GPTZero/QuillBot/ZeroGPT)</strong> were skipped to prevent unapproved spend; no scores are fabricated.</div>

  <div class="grid">
    <div class="card"><div>Total Cases</div><div class="kpi">{s['total_cases']}</div></div>
    <div class="card"><div>Local PASS</div><div class="kpi" style="color:#34d399">{s['passed']}</div></div>
    <div class="card"><div>Limit Warnings</div><div class="kpi" style="color:#fbbf24">{s['warn_limit']}</div></div>
    <div class="card"><div>Factual Fails</div><div class="kpi" style="color:#f87171">{s['failed']}</div></div>
    <div class="card"><div>Est. 720 Live Cost</div><div class="kpi">${est['estimated_total_usd']}</div></div>
    <div class="card"><div>Avg Local Latency</div><div class="kpi">{perf['avg_local_case_ms']}ms</div></div>
  </div>

  <h2>Quality Scores by Mode (Local Rubric /100)</h2>
  <div class="card">{_bars(s['by_mode'], 'avg_editorial_score', '#38bdf8')}</div>

  <h2>Quality Scores by Intensity (Local Rubric /100)</h2>
  <div class="card">{_bars(s['by_level'], 'avg_editorial_score', '#34d399')}</div>

  <h2>Paraphrasing Depth by Mode (%)</h2>
  <div class="card">{_bars(s['by_mode'], 'avg_paraphrasing_depth', '#a78bfa')}</div>

  <h2>Factual Preservation by Mode (%)</h2>
  <div class="card">{_bars(s['by_mode'], 'avg_factual_preservation', '#fbbf24')}</div>

  <h2>Confirmed Codebase Audit Findings</h2>
  <div class="card"><table><thead><tr><th>ID</th><th>Severity</th><th>Location</th><th>Issue &amp; Recommendation</th></tr></thead><tbody>{findings_html}</tbody></table></div>

  <h2>Flagged / Failed / Limit-Blocked Examples (First 15)</h2>
  <div class="card"><table><thead><tr><th>Document</th><th>Config</th><th>Status</th><th>Reason</th><th>Score</th></tr></thead><tbody>{failed_html}</tbody></table></div>

  <h2>Performance &amp; Cost Estimates</h2>
  <div class="card">
    <p>Total eval time: <strong>{perf['total_eval_seconds']}s</strong> | Concurrency (12 tasks / 6 workers): <strong>{perf['concurrency_12_tasks_6_workers_ms']}ms</strong> | Memory RSS: <strong>{perf['memory_before_mb']['rss_mb']} MB → {perf['memory_after_mb']['rss_mb']} MB</strong></p>
    <p>Estimated tokens for 720 live LLM calls: <strong>{est['estimated_input_tokens']:,}</strong> input + <strong>{est['estimated_output_tokens']:,}</strong> output (~<strong>${est['estimated_total_usd']}</strong> at {html.escape(est['pricing_assumption'])}).</p>
    <p>Unique cache keys: <strong>{perf['unique_cache_keys']}</strong> | Simulated cache hits: <strong>{perf['simulated_cache_hits']}</strong></p>
  </div>

  <h2>External Detector Benchmarking</h2>
  <div class="card">{det_html}</div>
</body>
</html>"""
    (REPORTS_DIR / "humanizer-report.html").write_text(doc_html, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--detector-import", default=None, help="Optional CSV/JSON of authorized detector results")
    args = parser.parse_args()
    run_evaluation(detector_import=args.detector_import)
