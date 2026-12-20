"""Stage 3 — Micro Analysis: POS distribution, lexical density, word frequency, n-grams, punctuation."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict

from services.dictionary_service import word_frequency_score
from services.linguistic_analyzer import (
    FUNCTION_WORDS,
    analyze_linguistics,
)


def analyze_micro(text: str) -> Dict[str, Any]:
    """
    Perform Stage 3 Micro Analysis returning POS distribution, lexical density,
    vocabulary diversity, word frequency distribution, repeated n-grams,
    grammatical consistency, punctuation distribution, and redundant expressions.
    """
    if not text or not text.strip():
        return {
            "pos_distribution": {},
            "lexical_density": 0.0,
            "vocabulary_diversity": 0.0,
            "word_frequency_distribution": {"common": 0, "moderate": 0, "rare": 0},
            "repeated_ngrams": [],
            "grammatical_consistency": 100.0,
            "punctuation_distribution": {},
            "redundant_expressions": [],
        }

    ling = analyze_linguistics(text)
    words = re.findall(r"\b[A-Za-z']+\b", text)
    content_words = [w.lower() for w in words if w.lower() not in FUNCTION_WORDS and len(w) > 2]

    # Word frequency distribution (common >= 4.5 Zipf, moderate 3.0-4.5, rare < 3.0)
    freq_dist = {"common": 0, "moderate": 0, "rare": 0}
    for w in content_words[:250]:
        z = word_frequency_score(w)
        if z is None:
            # Offline heuristic fallback by word length when wordfreq isn't installed
            if len(w) <= 6:
                freq_dist["common"] += 1
            elif len(w) <= 10:
                freq_dist["moderate"] += 1
            else:
                freq_dist["rare"] += 1
        elif z >= 4.5:
            freq_dist["common"] += 1
        elif z >= 3.0:
            freq_dist["moderate"] += 1
        else:
            freq_dist["rare"] += 1

    punct_counts = Counter(re.findall(r"[.,;:!?—–\-()\"']", text))
    punctuation_distribution = dict(punct_counts.most_common(12))

    # Grammatical consistency based on passive ratio and sentence-opening variety
    opening_raw = ling.get("sentence_opening_repetition", 0.0)
    opening_rep = float(opening_raw.get("repetition_rate", 0.0)) if isinstance(opening_raw, dict) else float(opening_raw or 0.0)
    grammatical_consistency = round(max(40.0, 100.0 - opening_rep * 0.5), 1)

    return {
        "pos_distribution": ling.get("pos_distribution", {}),
        "lexical_density": ling.get("lexical_density", 0.0),
        "vocabulary_diversity": ling.get("vocabulary_diversity", 0.0),
        "word_frequency_distribution": freq_dist,
        "repeated_ngrams": ling.get("repeated_ngrams", [])[:10],
        "grammatical_consistency": grammatical_consistency,
        "punctuation_distribution": punctuation_distribution,
        "redundant_expressions": ling.get("redundant_expressions", [])[:10],
    }
