"""Stage 1 — Macro Analysis: document-level structure, readability, coherence, and repetition."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from services.linguistic_analyzer import analyze_linguistics, compute_mattr, compute_mtld
from services.readability_analyzer import analyze_readability
from services.sentence_segmenter import split_sentences
from utils import compute_reading_time


def analyze_macro(text: str, is_markdown: bool = False) -> Dict[str, Any]:
    """
    Perform Stage 1 Macro Analysis on the complete document.
    Calculates word/sentence/paragraph counts, readability, vocabulary diversity,
    document coherence, repeated phrases, average sentence length, paragraph length
    distribution, and reading time.
    """
    clean = (text or "").strip()
    if not clean:
        return {
            "word_count": 0,
            "sentence_count": 0,
            "paragraph_count": 0,
            "readability_score": 0.0,
            "readability_grade": "N/A",
            "vocabulary_diversity": 0.0,
            "mtld": 0.0,
            "mattr": 0.0,
            "document_coherence": 0.0,
            "repeated_phrases": [],
            "avg_sentence_length": 0.0,
            "paragraph_length_distribution": [],
            "reading_time": {"minutes": 0, "seconds": 0, "label": "0 sec read"},
        }

    readability = analyze_readability(clean, is_markdown=is_markdown)
    words = re.findall(r"\b[A-Za-z0-9']+\b", clean)
    lower_words = [w.lower() for w in words]

    unique_words = len(set(lower_words))
    ttr = round(100.0 * unique_words / max(1, len(lower_words)), 1)
    mtld = compute_mtld(lower_words)
    mattr = compute_mattr(lower_words)

    paras = [p.strip() for p in re.split(r"\n\s*\n", clean) if p.strip()]
    para_dist: List[Dict[str, Any]] = [
        {"paragraph": idx + 1, "word_count": len(p.split())}
        for idx, p in enumerate(paras)
    ]

    # Document coherence: lexical overlap between adjacent paragraphs (0–100)
    if len(paras) <= 1:
        coherence = 85.0 if len(words) >= 20 else 70.0
    else:
        overlaps: List[float] = []
        for idx in range(len(paras) - 1):
            a = {w.lower() for w in re.findall(r"\b[A-Za-z]{3,}\b", paras[idx])}
            b = {w.lower() for w in re.findall(r"\b[A-Za-z]{3,}\b", paras[idx + 1])}
            if a and b:
                overlaps.append(len(a & b) / max(1, min(len(a), len(b))))
        avg_overlap = sum(overlaps) / max(1, len(overlaps)) if overlaps else 0.0
        coherence = round(min(100.0, max(30.0, 45.0 + avg_overlap * 110.0)), 1)

    ling = analyze_linguistics(clean)
    repeated_phrases = ling.get("repeated_ngrams", [])[:10]
    reading_time = compute_reading_time(clean)
    sents = split_sentences(clean)
    sent_count = len(sents)
    avg_len = round(readability["word_count"] / max(1, sent_count), 1)

    return {
        "word_count": readability["word_count"],
        "sentence_count": sent_count,
        "paragraph_count": len(paras),
        "readability_score": readability["flesch_reading_ease"],
        "readability_grade": readability["readability_grade"],
        "vocabulary_diversity": ttr,
        "mtld": mtld,
        "mattr": mattr,
        "document_coherence": coherence,
        "repeated_phrases": repeated_phrases,
        "avg_sentence_length": avg_len,
        "paragraph_length_distribution": para_dist,
        "reading_time": reading_time,
    }
