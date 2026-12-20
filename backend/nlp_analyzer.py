"""
NLP Analysis Engine powered by services.linguistic_analyzer (spaCy when available,
deterministic linguistic analysis otherwise — never simulated metrics).
"""

import re
import statistics
from typing import Any, Dict

from services.linguistic_analyzer import analyze_linguistics, get_spacy_nlp


def _get_spacy_nlp():
    return get_spacy_nlp()


def analyze_text_nlp(text: str) -> Dict[str, Any]:
    """Perform deep NLP analysis on text without simulated placeholder distributions."""
    if not text or not text.strip():
        return {
            "pos_distribution": {},
            "passive_voice_count": 0,
            "active_voice_count": 0,
            "entities": [],
            "avg_dependency_depth": 0.0,
            "hedging_markers_count": 0,
            "sentence_length_variance": 0.0,
            "lexical_density": 0.0,
            "mtld": 0.0,
            "mattr": 0.0,
            "has_spacy": False,
        }

    ling = analyze_linguistics(text)
    hedging_count = len(
        re.findall(
            r"\b(?:suggests?|appears?|seems?|tends? to|it is believed|arguably|points? to|indicates?|perhaps|might)\b",
            text,
            re.IGNORECASE,
        )
    )
    sent_count = max(1, ling["sentence_count"])
    passive_count = ling["passive_voice"]["count"]
    active_count = max(0, sent_count - passive_count)

    avg_depth = 0.0
    nlp = _get_spacy_nlp()
    if nlp is not None:
        doc = nlp(text)
        depths = [len(list(token.ancestors)) for token in doc]
        avg_depth = round(sum(depths) / max(1, len(depths)), 2)

    return {
        "pos_distribution": ling["pos_distribution"],
        "passive_voice_count": passive_count,
        "active_voice_count": active_count,
        "entities": ling["named_entities"][:15],
        "avg_dependency_depth": avg_depth,
        "hedging_markers_count": hedging_count,
        "sentence_length_variance": ling["sentence_length_distribution"]["stdev"],
        "lexical_density": ling["lexical_density"],
        "mtld": ling["vocabulary_diversity"]["mtld"],
        "mattr": ling["vocabulary_diversity"]["mattr"],
        "has_spacy": ling["has_spacy"],
    }
