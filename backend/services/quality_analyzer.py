"""Quality analysis service: computes before/after metrics, sentence & paragraph diffs, and warnings."""

from __future__ import annotations

import difflib
import re
from typing import Any, Dict, List, Optional

from rapidfuzz import fuzz

from ai_checker import AICheckEngine
from analyzer import analyze
from config import RewriteLevel, RewriteMode
from plain_language import sentences as split_sentences
from prompts.cloakwriter_v5 import detect_content_type
from services.linguistic_analyzer import analyze_linguistics
from services.semantic_validator import validate_paragraphs_and_document


def _split_paragraphs(text: str) -> List[str]:
    if not text or not text.strip():
        return []
    paras = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    return paras or [p.strip() for p in text.splitlines() if p.strip()]


def compute_sentence_changes(original: str, rewritten: str) -> Dict[str, Any]:
    """Align sentences between original and rewritten text to produce sentence-level change records."""
    orig_sents = [s.strip() for s in split_sentences(original.strip()) if s.strip()]
    rew_sents = [s.strip() for s in split_sentences(rewritten.strip()) if s.strip()]

    matcher = difflib.SequenceMatcher(None, [s.lower() for s in orig_sents], [s.lower() for s in rew_sents])
    items: List[Dict[str, Any]] = []
    changed_count = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                items.append({
                    "index": len(items),
                    "original": orig_sents[i1 + k],
                    "rewritten": rew_sents[j1 + k],
                    "status": "unchanged",
                    "similarity": 100.0,
                })
        elif tag == "replace":
            left = orig_sents[i1:i2]
            right = rew_sents[j1:j2]
            paired = min(len(left), len(right))
            for k in range(paired):
                sim = round(fuzz.ratio(left[k], right[k]), 1)
                status = "unchanged" if left[k].strip() == right[k].strip() else "changed"
                if status == "changed":
                    changed_count += 1
                items.append({
                    "index": len(items),
                    "original": left[k],
                    "rewritten": right[k],
                    "status": status,
                    "similarity": sim,
                })
            for k in range(paired, len(left)):
                changed_count += 1
                items.append({
                    "index": len(items),
                    "original": left[k],
                    "rewritten": "",
                    "status": "removed",
                    "similarity": 0.0,
                })
            for k in range(paired, len(right)):
                changed_count += 1
                items.append({
                    "index": len(items),
                    "original": "",
                    "rewritten": right[k],
                    "status": "added",
                    "similarity": 0.0,
                })
        elif tag == "delete":
            for s in orig_sents[i1:i2]:
                changed_count += 1
                items.append({
                    "index": len(items),
                    "original": s,
                    "rewritten": "",
                    "status": "removed",
                    "similarity": 0.0,
                })
        elif tag == "insert":
            for s in rew_sents[j1:j2]:
                changed_count += 1
                items.append({
                    "index": len(items),
                    "original": "",
                    "rewritten": s,
                    "status": "added",
                    "similarity": 0.0,
                })

    return {
        "changed_sentences": min(changed_count, len(rew_sents)),
        "total_sentences": len(rew_sents),
        "sentence_changes": items,
    }


def compute_paragraph_changes(original: str, rewritten: str) -> List[Dict[str, Any]]:
    """Compare original and rewritten paragraphs cleanly."""
    orig_paras = _split_paragraphs(original)
    rew_paras = _split_paragraphs(rewritten)
    count = max(len(orig_paras), len(rew_paras))
    results: List[Dict[str, Any]] = []
    for idx in range(count):
        op = orig_paras[idx] if idx < len(orig_paras) else ""
        rp = rew_paras[idx] if idx < len(rew_paras) else ""
        if op and rp:
            sim = round(fuzz.ratio(op, rp), 1)
            status = "unchanged" if op.strip() == rp.strip() else "changed"
        elif rp:
            sim = 0.0
            status = "added"
        else:
            sim = 0.0
            status = "removed"
        results.append({
            "index": idx,
            "original": op,
            "rewritten": rp,
            "status": status,
            "similarity": sim,
        })
    return results


def build_quality_analysis(
    original_text: str,
    rewritten_text: str,
    mode: RewriteMode,
    level: RewriteLevel,
    *,
    is_markdown: bool = False,
    english: bool = True,
    extra_warnings: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Compute authoritative before/after analysis strictly on the completed output.
    Never uses placeholder values.
    """
    before_stats = analyze(original_text, is_markdown=is_markdown).to_dict()
    after_stats = analyze(rewritten_text, is_markdown=is_markdown).to_dict()
    before_ling = analyze_linguistics(original_text, is_markdown=is_markdown)
    after_ling = analyze_linguistics(rewritten_text, is_markdown=is_markdown)

    validation = validate_paragraphs_and_document(
        original_text,
        rewritten_text,
        level=level,
        english=english,
    )
    sent_diff = compute_sentence_changes(original_text, rewritten_text)
    para_diff = compute_paragraph_changes(original_text, rewritten_text)
    ai_check = AICheckEngine.analyze(rewritten_text).to_dict()

    warnings = list(dict.fromkeys((validation.get("warnings") or []) + (extra_warnings or [])))

    return {
        "before": {
            **before_stats,
            "linguistics": before_ling,
        },
        "after": {
            **after_stats,
            "linguistics": after_ling,
        },
        "semantic_similarity": validation["semantic_similarity"],
        "paraphrasing_depth": validation["paraphrasing_depth"],
        "factual_preservation": validation["factual_preservation"],
        "content_type": detect_content_type(original_text, is_markdown=is_markdown),
        "meaning_preservation_score": validation["meaning_preservation_score"],
        "meaning_preserved": validation["meaning_preserved"],
        "changed_sentences": sent_diff["changed_sentences"],
        "preserved_entities": validation["preserved_entities"],
        "missing_entities": validation["missing_entities"],
        "warnings": warnings,
        "sentence_changes": sent_diff["sentence_changes"],
        "paragraph_changes": para_diff,
        "ai_check": ai_check,
        "similarity_metrics": {
            "fuzzy_similarity": validation["fuzzy_similarity"],
            "token_set_ratio": validation["token_set_ratio"],
            "tfidf_similarity": validation["tfidf_similarity"],
            "word_overlap": round(0.6 * validation["token_set_ratio"] + 0.4 * validation["tfidf_similarity"], 1),
            "semantic_similarity": validation["semantic_similarity"],
            "paraphrasing_depth": validation["paraphrasing_depth"],
            "factual_preservation": validation["factual_preservation"],
            "meaning_preservation_score": validation["meaning_preservation_score"],
            "is_duplicate": bool(original_text.strip() and original_text.strip() == rewritten_text.strip()),
        },
    }
