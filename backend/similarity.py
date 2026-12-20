"""Local English sentence embeddings with a separately labelled lexical fallback."""

from functools import lru_cache
import logging
from rapidfuzz import fuzz

logger = logging.getLogger(__name__)
MODEL = "sentence-transformers/all-MiniLM-L6-v2"


@lru_cache(maxsize=1)
def load_embedding_model():
    # Never download a model on a user's request. Docker preloads it at build time.
    try:
        from fastembed import TextEmbedding
        return TextEmbedding(model_name=MODEL, threads=2, local_files_only=True)
    except Exception as error:
        logger.warning("Embeddings unavailable (%s), using text overlap.", type(error).__name__)
        return None


def semantic_similarity(source: str, draft: str) -> float | None:
    model = load_embedding_model()
    if model is None:
        return None
    try:
        import numpy as np
        # Pool short chunks so the end of a long document contributes too.
        def chunks(text):
            words = text.split()
            return [" ".join(words[i:i + 96]) for i in range(0, len(words), 96)]
        a, b = chunks(source), chunks(draft)
        vectors = list(model.embed(a + b, batch_size=16))
        left = np.mean(vectors[:len(a)], axis=0)
        right = np.mean(vectors[len(a):], axis=0)
        cosine = float(left @ right) / max(float(np.linalg.norm(left) * np.linalg.norm(right)), 1e-9)
        return round(100 * min(1, max(0, cosine)), 1)
    except Exception as error:
        logger.warning("Embedding comparison failed (%s).", type(error).__name__)
        return None


def calculate_similarity_metrics(original_text: str, rewritten_text: str, *, english: bool = True) -> dict:
    valid = bool(original_text.strip() and rewritten_text.strip())
    token_set = fuzz.token_set_ratio(original_text, rewritten_text) if valid else 0
    token_sort = fuzz.token_sort_ratio(original_text, rewritten_text) if valid else 0
    semantic = semantic_similarity(original_text, rewritten_text) if valid and english else None
    overlap = round(0.7 * token_set + 0.3 * token_sort, 1)
    return {
        "fuzzy_similarity": round(fuzz.ratio(original_text, rewritten_text), 2) if valid else 0,
        "token_set_ratio": round(token_set, 2),
        "word_overlap": overlap,
        "semantic_similarity": semantic,
        "meaning_preservation_score": round(0.6 * semantic + 0.4 * token_set, 1) if semantic is not None else overlap,
        "is_duplicate": valid and original_text.strip() == rewritten_text.strip(),
    }


if __name__ == "__main__":
    from fastembed import TextEmbedding
    TextEmbedding(model_name=MODEL, threads=2)
