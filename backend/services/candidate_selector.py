"""Independent candidate deduplication, validation, ranking, and safe original fallback."""

from __future__ import annotations

from collections import Counter
from typing import Any, Callable, Dict, List, Optional, Sequence

from rapidfuzz import fuzz

from config import ENABLE_FACT_VALIDATION, ENABLE_GRAMMAR_CHECK, ENABLE_SEMANTIC_VALIDATION
from services.factual_validator import validate_facts
from services.grammar_validator import validate_grammar
from services.semantic_validator import tfidf_cosine_similarity
from similarity import semantic_similarity as default_semantic_similarity


def _normalize_key(text: str) -> str:
    return " ".join((text or "").lower().split())


def select_best_candidate(
    original: str,
    candidates: Sequence[Dict[str, str]],
    protected_keywords: Optional[Sequence[str]] = None,
    min_semantic: float = 55.0,
    min_lexical_change: float = 4.0,
    enable_semantic: Optional[bool] = None,
    enable_fact: Optional[bool] = None,
    enable_grammar: Optional[bool] = None,
    semantic_fn: Optional[Callable[[str, str], Optional[float]]] = None,
) -> Dict[str, Any]:
    """
    Evaluate independent model candidates for a single sentence:
    - Deduplicates identical candidates
    - Rejects copies, factual/entity/keyword shifts, grammar regressions, truncation, and semantic drift
    - Ranks surviving candidates by natural clarity + meaningful wording change + semantic fidelity
    - Keeps the original sentence when no candidate passes
    """
    use_sem = ENABLE_SEMANTIC_VALIDATION if enable_semantic is None else enable_semantic
    use_fact = ENABLE_FACT_VALIDATION if enable_fact is None else enable_fact
    use_gram = ENABLE_GRAMMAR_CHECK if enable_grammar is None else enable_grammar
    sem_scorer = semantic_fn or default_semantic_similarity

    orig_clean = (original or "").strip()
    orig_norm = _normalize_key(orig_clean)

    seen_norms: set[str] = set()
    generated_count = 0
    duplicate_count = 0
    rejected_count = 0
    rejection_reasons: Counter[str] = Counter()
    accepted: List[Dict[str, Any]] = []

    for item in candidates:
        cand_text = (item.get("text") or "").strip()
        cand_model = item.get("model") or "local"
        if not cand_text:
            continue
        generated_count += 1
        norm = _normalize_key(cand_text)

        if norm in seen_norms:
            duplicate_count += 1
            rejected_count += 1
            rejection_reasons["duplicate"] += 1
            continue
        seen_norms.add(norm)

        if norm == orig_norm:
            rejected_count += 1
            rejection_reasons["unchanged_copy"] += 1
            continue

        # 1. Factual, entity, numeric, negation, and protected-keyword checks
        if use_fact:
            fact_res = validate_facts(
                orig_clean,
                cand_text,
                protected_keywords=protected_keywords,
                allow_reorder=False,
            )
            if not fact_res["passed"]:
                rejected_count += 1
                for r in fact_res["reasons"]:
                    rejection_reasons[r] += 1
                continue

        # 2. Grammar & completeness check
        gram_score = 100.0
        if use_gram:
            gram_res = validate_grammar(orig_clean, cand_text)
            if not gram_res["passed"]:
                rejected_count += 1
                for r in gram_res["reasons"]:
                    rejection_reasons[r] += 1
                continue
            gram_score = gram_res["grammar_score"]

        # 3. Lexical change & semantic similarity checks (kept separate)
        fuzzy_sim = float(fuzz.ratio(orig_clean, cand_text))
        lexical_change = max(0.0, 100.0 - fuzzy_sim)
        if lexical_change < min_lexical_change:
            rejected_count += 1
            rejection_reasons["minimal_change"] += 1
            continue

        tfidf_sim = tfidf_cosine_similarity(orig_clean, cand_text)
        sem_sim: Optional[float] = None
        if use_sem:
            sem_sim = sem_scorer(orig_clean, cand_text)
            if sem_sim is not None and sem_sim < min_semantic:
                rejected_count += 1
                rejection_reasons["low_semantic_similarity"] += 1
                continue
            if sem_sim is None:
                # Conservative offline fallback when embedding weights are uncached
                token_set = float(fuzz.token_set_ratio(orig_clean, cand_text))
                if max(tfidf_sim, token_set) < max(35.0, min_semantic - 15.0):
                    rejected_count += 1
                    rejection_reasons["low_lexical_overlap"] += 1
                    continue

        # Ranking favors semantic fidelity + strong grammar + meaningful (not extreme) wording novelty
        fidelity = sem_sim if sem_sim is not None else max(tfidf_sim, float(fuzz.token_set_ratio(orig_clean, cand_text)))
        novelty_sweet_spot = 100.0 - abs(lexical_change - 38.0) * 1.1
        novelty_score = max(0.0, min(100.0, novelty_sweet_spot))
        score = round(0.45 * fidelity + 0.30 * novelty_score + 0.25 * gram_score, 2)

        accepted.append({
            "text": cand_text,
            "model": cand_model,
            "score": score,
            "semantic_similarity": sem_sim,
            "tfidf_similarity": tfidf_sim,
            "lexical_change": round(lexical_change, 1),
            "grammar_score": gram_score,
        })

    if not accepted:
        return {
            "selected": orig_clean,
            "selected_model": "original",
            "changed": False,
            "score": None,
            "semantic_similarity": 100.0,
            "generated_count": generated_count,
            "duplicate_count": duplicate_count,
            "rejected_count": rejected_count,
            "rejection_reasons": dict(rejection_reasons),
            "accepted_count": 0,
        }

    accepted.sort(key=lambda c: c["score"], reverse=True)
    best = accepted[0]
    return {
        "selected": best["text"],
        "selected_model": best["model"],
        "changed": True,
        "score": best["score"],
        "semantic_similarity": best["semantic_similarity"],
        "generated_count": generated_count,
        "duplicate_count": duplicate_count,
        "rejected_count": rejected_count,
        "rejection_reasons": dict(rejection_reasons),
        "accepted_count": len(accepted),
    }
