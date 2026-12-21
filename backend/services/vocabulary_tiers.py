"""
Three-tier vocabulary suggestion system, writing-pattern detector, and voice presets.
Adapted conceptually for CloakWriter's Python backend (keeps technical/protected terms
intact and separates editorial suggestions from authorship estimates).
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, List

from services.simple_dictionary import load_cloakwriter_csv

# Illustrative sentence-length style preferences (not strict requirements)
VOICE_PRESETS: Dict[str, Dict[str, Any]] = {
    "casual": {"target_avg_sentence_words": 12, "contractions": True, "register": "conversational"},
    "professional": {"target_avg_sentence_words": 16, "contractions": False, "register": "business"},
    "technical": {"target_avg_sentence_words": 18, "contractions": False, "register": "technical"},
    "warm": {"target_avg_sentence_words": 17, "contractions": True, "register": "friendly"},
    "blunt": {"target_avg_sentence_words": 10, "contractions": True, "register": "direct"},
}

_PATTERN_RULES: List[tuple[str, str, str]] = [
    ("generic_intro_conclusion", r"\b(?:in today's fast-paced world|in conclusion,|to summarize,|all in all,)\b", "Replace generic opener/closer with a direct point."),
    ("inflated_importance", r"\b(?:plays a pivotal role|a remarkable testament to|game-changing|revolutionary|groundbreaking)\b", "Replace inflated claim with concrete evidence from the source."),
    ("unsupported_research", r"\b(?:studies show|research proves|experts agree|scientifically proven)\b", "Cite the specific source or soften if unsupported."),
    ("chatbot_greeting_closing", r"\b(?:certainly!|here is your|i hope this helps|feel free to ask)\b", "Remove conversational assistant filler."),
    ("unfilled_placeholder", r"(?:\[[A-Z _]{3,}\]|\{\{[^}]+\}\}|\bTODO\b|\bTBD\b)", "Fill or remove the template placeholder."),
]


def detect_writing_patterns(text: str) -> List[Dict[str, str]]:
    """Detect explainable editorial patterns (generic intros, inflated claims, placeholders, etc.)."""
    if not text or not text.strip():
        return []
    findings: List[Dict[str, str]] = []
    for category, pattern, suggestion in _PATTERN_RULES:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            findings.append({
                "category": category,
                "matched": m.group(0),
                "suggestion": suggestion,
            })
    return findings


def analyze_vocabulary_tiers(text: str) -> Dict[str, Any]:
    """
    Classify matched terms from CloakWriter-Words.csv into:
      - tier_1: formulaic expressions ('Try') -> always suggest reviewing
      - tier_2: context-dependent ('Check context'/'Restructure') -> suggest when >= 2 occur together
      - tier_3: ordinary repeated words -> suggest when repeated >= 3 times
      - protected: 'Keep' terms -> preserve as-is
    """
    if not text or not text.strip():
        return {"tier_1": [], "tier_2": [], "tier_3": [], "protected": []}

    csv_map = load_cloakwriter_csv()
    lower_text = text.lower()
    word_counts = Counter(re.findall(r"\b[a-z]{4,}\b", lower_text))

    tier_1: List[Dict[str, str]] = []
    tier_2_pool: List[Dict[str, str]] = []
    protected: List[str] = []

    for term, entry in csv_map.items():
        if len(term) < 4:
            continue
        if " " in term:
            if term not in lower_text:
                continue
        elif word_counts.get(term, 0) == 0:
            continue

        action = entry.get("action", "")
        if action == "Keep":
            protected.append(term)
        elif action == "Try":
            tier_1.append({"term": term, "suggestion": entry.get("plain", "")})
        elif action in ("Check context", "Restructure"):
            tier_2_pool.append({"term": term, "suggestion": entry.get("plain", ""), "action": action})

    # Tier 2 only surfaces when multiple context-dependent expressions co-occur
    tier_2 = tier_2_pool if len(tier_2_pool) >= 2 else []

    # Tier 3: ordinary words repeated >= 3 times (excluding common function words)
    _skip = {"that", "this", "with", "from", "they", "have", "were", "been", "will", "their", "about", "which", "there"}
    tier_3 = [
        {"word": w, "count": cnt}
        for w, cnt in word_counts.most_common(12)
        if cnt >= 3 and w not in _skip
    ][:6]

    return {
        "tier_1": tier_1[:15],
        "tier_2": tier_2[:15],
        "tier_3": tier_3,
        "protected": protected[:20],
    }
