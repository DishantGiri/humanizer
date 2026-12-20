"""Stage 2 — Sentence Analysis: character spans, grammar, readability, repetition, and clarity."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, List

import textstat

from services.grammar_checker import find_grammar_issues
from services.sentence_segmenter import split_sentences

_CLICHE_PATTERNS = [
    (r"\bin today's fast-paced world\b", "Replace stock opener with a direct statement."),
    (r"\bit is important to note that\b", "Cut filler phrase and state the point directly."),
    (r"\bit is worth noting that\b", "Cut filler phrase and state the point directly."),
    (r"\bplays a (?:pivotal|crucial) role\b", "Use a specific verb instead of 'plays a pivotal role'."),
    (r"\bin order to\b", "Shorten 'in order to' to 'to'."),
    (r"\bdue to the fact that\b", "Replace 'due to the fact that' with 'because'."),
]


def analyze_sentences(text: str) -> List[Dict[str, Any]]:
    """
    Perform Stage 2 Sentence Analysis returning character offsets, grammar issues,
    readability issues, repeated expressions, clarity suggestions, and complexity.
    """
    if not text or not text.strip():
        return []

    raw_sentences = split_sentences(text)
    results: List[Dict[str, Any]] = []
    cursor = 0

    # Pre-count 2-gram stems across the document to flag repeated expressions
    all_bigrams: Counter[str] = Counter()
    for s in raw_sentences:
        toks = re.findall(r"\b[a-zA-Z]{3,}\b", s.lower())
        for i in range(len(toks) - 1):
            all_bigrams[f"{toks[i]} {toks[i + 1]}"] += 1

    for idx, sent in enumerate(raw_sentences):
        start_pos = text.find(sent, cursor)
        if start_pos == -1:
            start_pos = max(0, cursor)
        end_pos = start_pos + len(sent)
        cursor = end_pos

        words = sent.split()
        word_count = len(words)

        # Grammar issues for this sentence
        grammar_issues = [g["message"] for g in find_grammar_issues(sent)]

        # Readability & complexity (guard textstat/cmudict in offline or restricted environments)
        try:
            fk_ease = round(float(textstat.flesch_reading_ease(sent)), 1) if word_count >= 3 else 70.0
        except Exception:
            fk_ease = 60.0
        readability_issues: List[str] = []
        if word_count > 28:
            readability_issues.append(f"Long sentence ({word_count} words); consider splitting.")
        if fk_ease < 35.0 and word_count >= 8:
            readability_issues.append(f"Dense phrasing (Flesch ease {fk_ease}).")

        if word_count >= 25 or fk_ease < 35.0:
            complexity = "high"
        elif word_count >= 14 or fk_ease < 55.0:
            complexity = "medium"
        else:
            complexity = "low"

        # Repeated expressions
        toks = re.findall(r"\b[a-zA-Z]{3,}\b", sent.lower())
        repeated_exprs = [
            f"{toks[i]} {toks[i + 1]}"
            for i in range(len(toks) - 1)
            if all_bigrams[f"{toks[i]} {toks[i + 1]}"] >= 3
        ]
        repeated_exprs = list(dict.fromkeys(repeated_exprs))[:3]

        # Clarity suggestions
        clarity_suggestions: List[str] = []
        for pattern, tip in _CLICHE_PATTERNS:
            if re.search(pattern, sent, re.IGNORECASE):
                clarity_suggestions.append(tip)
        if word_count > 30:
            clarity_suggestions.append("Break into two shorter sentences for easier reading.")

        has_issue = bool(grammar_issues or readability_issues or clarity_suggestions or repeated_exprs)
        results.append({
            "sentence_id": idx + 1,
            "original_sentence": sent,
            "start": start_pos,
            "end": end_pos,
            "word_count": word_count,
            "grammar_issues": grammar_issues,
            "readability_issues": readability_issues,
            "repeated_expressions": repeated_exprs,
            "clarity_suggestions": clarity_suggestions,
            "sentence_complexity": complexity,
            "status": "needs_review" if has_issue else "clean",
        })

    return results
