"""Stage 4 — Final Assessment: combines Macro, Sentence, and Micro metrics into separate quality scores."""

from __future__ import annotations

import time
from typing import Any, Dict, Optional

from services.detector_checker import run_detector_checks
from services.grammar_checker import check_grammar
from services.macro_analyzer import analyze_macro
from services.micro_analyzer import analyze_micro
from services.semantic_validator import validate_paragraphs_and_document
from services.sentence_analyzer import analyze_sentences
from services.vocabulary_tiers import analyze_vocabulary_tiers, detect_writing_patterns


def evaluate_document_quality(
    text: str,
    original_text: Optional[str] = None,
    is_markdown: bool = False,
    include_external_detectors: bool = False,
) -> Dict[str, Any]:
    """
    Run all 4 independent analysis stages (Macro, Sentence, Micro, Final Assessment).
    Keeps linguistic editorial quality strictly separate from AI-signal indicators.
    """
    t0 = time.monotonic()

    macro = analyze_macro(text, is_markdown=is_markdown)
    sentences = analyze_sentences(text)
    micro = analyze_micro(text)
    grammar = check_grammar(text)

    # Separate editorial quality dimensions (0–100)
    grammar_quality = float(grammar["grammar_score"])
    readability_raw = float(macro["readability_score"])
    # Map Flesch Reading Ease into a balanced 0–100 readability quality score
    readability_quality = round(min(100.0, max(20.0, readability_raw + 25.0)), 1)

    clarity_penalties = sum(len(s["clarity_suggestions"]) + len(s["readability_issues"]) for s in sentences)
    clarity_score = round(max(30.0, 100.0 - clarity_penalties * 5.0), 1)

    vocab_div = float(macro["vocabulary_diversity"])
    vocab_score = round(min(100.0, max(30.0, vocab_div * 1.35)), 1)

    writing_consistency = float(micro["grammatical_consistency"])
    rep_count = len(micro["repeated_ngrams"]) + len(micro["redundant_expressions"])
    repetition_score = round(max(25.0, 100.0 - rep_count * 7.5), 1)

    meaning_preservation: Optional[float] = None
    if original_text and original_text.strip() and original_text.strip() != text.strip():
        sem = validate_paragraphs_and_document(original_text, text)
        meaning_preservation = float(sem.get("factual_preservation") or sem.get("meaning_preservation_score") or 90.0)

    parts = [
        grammar_quality * 0.22,
        readability_quality * 0.16,
        clarity_score * 0.18,
        vocab_score * 0.14,
        writing_consistency * 0.15,
        repetition_score * 0.15,
    ]
    overall_editorial_quality = round(sum(parts), 1)

    # Keep AI authorship signals strictly separate from editorial quality
    detector_report = run_detector_checks(text, include_external=include_external_detectors)

    return {
        "processing_time_ms": int((time.monotonic() - t0) * 1000),
        "macro": macro,
        "sentences": sentences,
        "micro": micro,
        "assessment": {
            "grammar_quality": round(grammar_quality, 1),
            "readability": readability_quality,
            "clarity": clarity_score,
            "vocabulary_diversity": vocab_score,
            "writing_consistency": round(writing_consistency, 1),
            "repetition": repetition_score,
            "meaning_preservation": meaning_preservation,
            "overall_editorial_quality": overall_editorial_quality,
        },
        "vocabulary_tiers": analyze_vocabulary_tiers(text),
        "writing_patterns": detect_writing_patterns(text),
        "ai_signals": detector_report,
    }
