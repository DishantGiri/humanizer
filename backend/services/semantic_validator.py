"""Semantic validation service with batch embeddings, TF-IDF cosine, and separate fact/entity checks."""

from __future__ import annotations

import logging
import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional

import numpy as np
from rapidfuzz import fuzz

from config import RewriteLevel
from plain_language import sentences as split_sentences
from rewrite_quality import consistency_issue
from services.linguistic_analyzer import FUNCTION_WORDS, extract_named_entities
from similarity import load_embedding_model

logger = logging.getLogger(__name__)


def batch_embed_texts(texts: List[str], batch_size: int = 16) -> Optional[np.ndarray]:
    """Generate normalized embeddings in a single batched pass using the preloaded model."""
    model = load_embedding_model()
    if model is None or not texts:
        return None
    try:
        vectors = list(model.embed(texts, batch_size=batch_size))
        arr = np.asarray(vectors, dtype=np.float32)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms = np.maximum(norms, 1e-9)
        return arr / norms
    except Exception as err:
        logger.warning("Batch embedding failed (%s).", type(err).__name__)
        return None


def _cosine_pct(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
    cos = float(np.dot(vec_a, vec_b)) / max(float(np.linalg.norm(vec_a) * np.linalg.norm(vec_b)), 1e-9)
    return round(100.0 * min(1.0, max(0.0, cos)), 1)


def tfidf_cosine_similarity(text_a: str, text_b: str) -> float:
    """Statistical TF-IDF cosine similarity (uses scikit-learn if present, else pure NumPy)."""
    if not text_a.strip() or not text_b.strip():
        return 0.0
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity
        vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
        mat = vec.fit_transform([text_a, text_b])
        sim = float(cosine_similarity(mat[0:1], mat[1:2])[0][0])
        return round(100.0 * min(1.0, max(0.0, sim)), 1)
    except Exception:
        toks_a = [w for w in re.findall(r"[a-zA-Z0-9']+", text_a.lower()) if w not in FUNCTION_WORDS]
        toks_b = [w for w in re.findall(r"[a-zA-Z0-9']+", text_b.lower()) if w not in FUNCTION_WORDS]
        if not toks_a or not toks_b:
            return round(fuzz.token_set_ratio(text_a, text_b), 1)
        ca, cb = Counter(toks_a), Counter(toks_b)
        vocab = set(ca) | set(cb)
        dot = sum(ca[w] * cb[w] for w in vocab)
        na = math.sqrt(sum(v * v for v in ca.values()))
        nb = math.sqrt(sum(v * v for v in cb.values()))
        if na == 0 or nb == 0:
            return 0.0
        return round(100.0 * dot / (na * nb), 1)


def check_preserved_entities(original: str, rewritten: str) -> Dict[str, Any]:
    """Verify named entities and numbers separately from wording similarity."""
    orig_entities = extract_named_entities(original)
    rew_lower = rewritten.lower()
    rew_words = set(re.findall(r"\b\w+\b", rew_lower))

    preserved: List[str] = []
    missing: List[str] = []
    for ent in orig_entities:
        ent_text = ent["text"]
        ent_lower = ent_text.lower()
        if ent_lower in rew_lower or all(part in rew_words for part in re.findall(r"\b\w+\b", ent_lower)):
            if ent_text not in preserved:
                preserved.append(ent_text)
        else:
            if ent_text not in missing:
                missing.append(ent_text)

    return {
        "preserved_entities": preserved,
        "missing_entities": missing,
        "entity_preservation_rate": round(100.0 * len(preserved) / max(1, len(orig_entities)), 1) if orig_entities else 100.0,
    }


def validate_paragraphs_and_document(
    original: str,
    rewritten: str,
    level: RewriteLevel = RewriteLevel.MODERATE,
    english: bool = True,
) -> Dict[str, Any]:
    """
    Stage 6: Compare original and rewritten documents at document and paragraph level,
    with separate factual and entity checks.
    Thresholds adapt to intensity so Ultra mode can rebuild structure freely without
    being rejected by overly strict lexical similarity checks.
    """
    level_val = int(level)
    # Ultra mode reconstructs structure; lower lexical overlap is expected and healthy.
    min_semantic = {1: 55.0, 2: 45.0, 3: 38.0, 4: 30.0}.get(level_val, 45.0)

    orig_paras = [p.strip() for p in re.split(r"\n\s*\n", original.strip()) if p.strip()]
    rew_paras = [p.strip() for p in re.split(r"\n\s*\n", rewritten.strip()) if p.strip()]

    # Batch embeddings for document + paragraphs in a single call
    semantic_doc: Optional[float] = None
    para_similarities: List[Optional[float]] = []

    if english and original.strip() and rewritten.strip():
        def _doc_chunks(t: str) -> List[str]:
            w = t.split()
            return [" ".join(w[i : i + 96]) for i in range(0, len(w), 96)] or [t]

        orig_chunks = _doc_chunks(original)
        rew_chunks = _doc_chunks(rewritten)
        paired_count = min(len(orig_paras), len(rew_paras)) if len(orig_paras) == len(rew_paras) and len(orig_paras) > 1 else 0
        batch_inputs = orig_chunks + rew_chunks + (orig_paras[:paired_count] + rew_paras[:paired_count] if paired_count else [])
        vecs = batch_embed_texts(batch_inputs)
        if vecs is not None and len(vecs) == len(batch_inputs):
            v_orig = np.mean(vecs[: len(orig_chunks)], axis=0)
            v_rew = np.mean(vecs[len(orig_chunks) : len(orig_chunks) + len(rew_chunks)], axis=0)
            semantic_doc = _cosine_pct(v_orig, v_rew)
            if paired_count:
                offset = len(orig_chunks) + len(rew_chunks)
                for idx in range(paired_count):
                    para_similarities.append(_cosine_pct(vecs[offset + idx], vecs[offset + paired_count + idx]))

    tfidf_sim = tfidf_cosine_similarity(original, rewritten)
    token_set = round(fuzz.token_set_ratio(original, rewritten), 1) if original.strip() and rewritten.strip() else 0.0
    fuzzy_ratio = round(fuzz.ratio(original, rewritten), 1) if original.strip() and rewritten.strip() else 0.0

    # Separate factual & entity checks
    fact_issue = consistency_issue(original, rewritten, allow_reorder=(level_val >= 3))
    entity_report = check_preserved_entities(original, rewritten)

    warnings: List[str] = []
    flagged_paragraphs: List[int] = []

    if fact_issue:
        warnings.append(fact_issue)

    if entity_report["missing_entities"]:
        warnings.append(
            f"Verify entities that may have changed: {', '.join(entity_report['missing_entities'][:5])}"
        )

    if semantic_doc is not None and semantic_doc < min_semantic:
        warnings.append(
            f"Document semantic similarity ({semantic_doc}%) is below the {min_semantic}% threshold for this intensity."
        )

    for idx, p_sim in enumerate(para_similarities):
        if p_sim is not None and p_sim < max(25.0, min_semantic - 8.0):
            flagged_paragraphs.append(idx)
            warnings.append(f"Paragraph {idx + 1} drifted semantically ({p_sim}%).")

    # Paragraph-level checks when paragraph counts match
    if len(orig_paras) == len(rew_paras):
        for idx, (op, rp) in enumerate(zip(orig_paras, rew_paras)):
            p_issue = consistency_issue(op, rp, allow_reorder=(level_val >= 3))
            if p_issue and idx not in flagged_paragraphs:
                flagged_paragraphs.append(idx)

    # Separate paraphrasing depth (wording/structure novelty) from factual preservation.
    protected_tokens = {
        tok.lower()
        for ent in entity_report["preserved_entities"]
        for tok in re.findall(r"[a-zA-Z0-9']+", ent)
    }
    def _mutable_content(t: str) -> set[str]:
        return {
            w for w in re.findall(r"[a-zA-Z']+", t.lower())
            if w not in FUNCTION_WORDS and w not in protected_tokens and len(w) > 2
        }

    if not original.strip() or original.strip() == rewritten.strip():
        paraphrasing_depth = 0.0
    else:
        orig_mut = _mutable_content(original)
        rew_mut = _mutable_content(rewritten)
        union_len = len(orig_mut | rew_mut)
        vocab_novelty = 100.0 * (1.0 - (len(orig_mut & rew_mut) / union_len)) if union_len else (100.0 - fuzzy_ratio)
        seq_novelty = max(0.0, 100.0 - fuzzy_ratio)
        paraphrasing_depth = round(min(100.0, max(0.0, 0.55 * seq_novelty + 0.45 * vocab_novelty)), 1)

    fact_integrity = 100.0 if fact_issue is None else 40.0
    entity_rate = entity_report["entity_preservation_rate"]
    if semantic_doc is not None:
        factual_preservation = round(0.4 * fact_integrity + 0.4 * entity_rate + 0.2 * semantic_doc, 1)
    else:
        factual_preservation = round(0.5 * fact_integrity + 0.5 * entity_rate, 1)

    # Composite meaning preservation score
    if semantic_doc is not None:
        preservation_score = round(0.65 * semantic_doc + 0.35 * max(tfidf_sim, token_set), 1)
    else:
        preservation_score = round(0.55 * tfidf_sim + 0.45 * token_set, 1)

    meaning_preserved = (
        fact_issue is None
        and (semantic_doc is None or semantic_doc >= min_semantic)
        and (len(entity_report["missing_entities"]) == 0 or entity_rate >= 70.0)
    )

    return {
        "meaning_preserved": meaning_preserved,
        "meaning_preservation_score": preservation_score,
        "paraphrasing_depth": paraphrasing_depth,
        "factual_preservation": factual_preservation,
        "semantic_similarity": semantic_doc,
        "tfidf_similarity": tfidf_sim,
        "token_set_ratio": token_set,
        "fuzzy_similarity": fuzzy_ratio,
        "fact_issue": fact_issue,
        "preserved_entities": entity_report["preserved_entities"],
        "missing_entities": entity_report["missing_entities"],
        "flagged_paragraphs": flagged_paragraphs,
        "paragraph_similarities": para_similarities,
        "warnings": warnings,
    }
