"""Grammar and sentence-completeness validator wrapping services.grammar_checker."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from services.grammar_checker import check_grammar

_TERMINAL_PUNCT_RE = re.compile(r"[.!?\"'”’\)\]]\s*$")


def validate_grammar(
    original: str,
    candidate: str,
    use_languagetool: bool = False,
) -> Dict[str, Any]:
    """
    Validate grammar quality and reject candidates that introduce regressions or truncation.
    """
    reasons: List[str] = []
    if not candidate or not candidate.strip():
        return {
            "passed": False,
            "reasons": ["empty_candidate"],
            "grammar_score": 0.0,
            "issues_count": 1,
            "original_issues_count": 0,
        }

    orig_stripped = original.strip()
    cand_stripped = candidate.strip()

    # Reject likely truncated sentence outputs
    orig_words = orig_stripped.split()
    cand_words = cand_stripped.split()
    if len(orig_words) >= 6 and len(cand_words) < max(3, int(len(orig_words) * 0.45)):
        reasons.append("truncated_sentence")
    if len(orig_words) >= 6 and len(cand_words) > int(len(orig_words) * 2.2) + 8:
        reasons.append("expanded_hallucination")

    if _TERMINAL_PUNCT_RE.search(orig_stripped) and not _TERMINAL_PUNCT_RE.search(cand_stripped):
        reasons.append("missing_terminal_punctuation")

    orig_check = check_grammar(orig_stripped, use_languagetool=use_languagetool)
    cand_check = check_grammar(cand_stripped, use_languagetool=use_languagetool)

    if cand_check["issues_count"] > orig_check["issues_count"]:
        reasons.append("grammar_regression")

    return {
        "passed": len(reasons) == 0,
        "reasons": reasons,
        "grammar_score": cand_check["grammar_score"],
        "issues_count": cand_check["issues_count"],
        "original_issues_count": orig_check["issues_count"],
    }
