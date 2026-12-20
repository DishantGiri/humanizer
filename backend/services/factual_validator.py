"""Factual, named-entity, negation, numeric, and protected-keyword validation."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

from rewrite_quality import consistency_issue
from services.semantic_validator import check_preserved_entities
from writing import keyword_count

_NEGATION_RE = re.compile(
    r"\b(?:not|no|never|none|neither|nor|without|cannot|can't|won't|don't|doesn't|didn't|isn't|aren't|wasn't|weren't|hardly|scarcely|barely)\b",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(r"\$?\d+(?:[.,]\d+)?%?")
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)


def _extract_numbers(text: str) -> List[str]:
    return [m.replace(",", "") for m in _NUMBER_RE.findall(text)]


def validate_facts(
    original: str,
    candidate: str,
    protected_keywords: Optional[Sequence[str]] = None,
    allow_reorder: bool = False,
    format_override: bool = False,
) -> Dict[str, Any]:
    """
    Compare candidate against original for factual fidelity.
    Returns `passed=False` if any critical number, entity, URL, keyword, or polarity check fails.
    """
    reasons: List[str] = []

    if not candidate or not candidate.strip():
        return {
            "passed": False,
            "reasons": ["empty_candidate"],
            "fact_issue": "Empty candidate text.",
            "preserved_entities": [],
            "missing_entities": [],
            "entity_preservation_rate": 0.0,
        }

    # 1. Existing repository consistency check (numbers, dates, negation, names, citations)
    fact_issue = consistency_issue(
        original,
        candidate,
        allow_reorder=allow_reorder,
        format_override=format_override,
    )
    if fact_issue:
        reasons.append("consistency_issue")

    # 2. Exact numeric preservation at sentence level (strict even when allow_reorder is False)
    if not allow_reorder:
        orig_nums = sorted(_extract_numbers(original))
        cand_nums = sorted(_extract_numbers(candidate))
        if orig_nums != cand_nums:
            reasons.append("changed_numbers")

    # 3. URL preservation
    orig_urls = set(_URL_RE.findall(original))
    if orig_urls and not orig_urls.issubset(set(_URL_RE.findall(candidate))):
        reasons.append("missing_url")

    # 4. Polarity flip guard (short sentences must not lose/invent negation)
    orig_has_neg = bool(_NEGATION_RE.search(original))
    cand_has_neg = bool(_NEGATION_RE.search(candidate))
    if not allow_reorder and orig_has_neg != cand_has_neg:
        reasons.append("negation_shift")

    # 5. Named-entity preservation
    entity_report = check_preserved_entities(original, candidate)
    if entity_report["missing_entities"]:
        reasons.append("missing_entities")

    # 6. User-protected keywords exact count preservation
    if protected_keywords:
        for kw in protected_keywords:
            if keyword_count(original, kw) > 0 and keyword_count(candidate, kw) < keyword_count(original, kw):
                reasons.append("missing_protected_keyword")
                break

    dedup_reasons = list(dict.fromkeys(reasons))
    return {
        "passed": len(dedup_reasons) == 0,
        "reasons": dedup_reasons,
        "fact_issue": fact_issue,
        "preserved_entities": entity_report["preserved_entities"],
        "missing_entities": entity_report["missing_entities"],
        "entity_preservation_rate": entity_report["entity_preservation_rate"],
    }
