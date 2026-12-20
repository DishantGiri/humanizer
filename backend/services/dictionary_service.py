"""
Modular English dictionary service combining:
  - NLTK WordNet (offline if locally cached): definitions, synonyms, antonyms, examples, POS
  - wordfreq (optional): Zipf frequency ranking so simpler everyday synonyms rank first
  - spaCy + lemminflect (optional): POS/context-aware word-form inflection
  - RapidFuzz + curated simple_words.json: guaranteed offline fallback with zero downloads

Never downloads corpora or models during API requests.
Never blindly replaces every word in a document—suggestions should be filtered by context,
factual validation, semantic similarity, and grammar checks.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any, Dict, List, Optional

from rapidfuzz import fuzz, process

from services.simple_dictionary import load_cloakwriter_csv, load_simple_word_dictionary

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _wordnet_available() -> bool:
    try:
        import nltk.data
        nltk.data.find("corpora/wordnet")
        return True
    except Exception:
        return False


@lru_cache(maxsize=1)
def _wordfreq_fn():
    try:
        from wordfreq import zipf_frequency
        return zipf_frequency
    except Exception:
        return None


@lru_cache(maxsize=1)
def _spacy_nlp():
    try:
        import spacy
        if spacy.util.is_package("en_core_web_sm"):
            return spacy.load("en_core_web_sm", disable=["ner"])
    except Exception:
        pass
    return None


@lru_cache(maxsize=1)
def _lemminflect_fn():
    try:
        from lemminflect import getInflection
        return getInflection
    except Exception:
        return None


def dictionary_capabilities() -> Dict[str, bool]:
    """Report which dictionary backends are currently available offline."""
    return {
        "simple_words_json": True,
        "cloakwriter_words_csv": bool(load_cloakwriter_csv()),
        "wordnet": _wordnet_available(),
        "wordfreq": _wordfreq_fn() is not None,
        "spacy": _spacy_nlp() is not None,
        "lemminflect": _lemminflect_fn() is not None,
    }


def word_frequency_score(word: str, lang: str = "en") -> Optional[float]:
    """Return Zipf usage frequency (0–8 scale, ~4–6 = common everyday words) if wordfreq is installed."""
    zf = _wordfreq_fn()
    if zf is None or not word:
        return None
    try:
        return round(float(zf(word, lang)), 2)
    except Exception:
        return None


def rank_by_simplicity(candidates: List[str], lang: str = "en") -> List[Dict[str, Any]]:
    """
    Sort synonym candidates so common, everyday words appear first.
    Uses wordfreq Zipf scores when installed; otherwise orders shorter plain words ahead of rarer long ones.
    """
    zf = _wordfreq_fn()
    ranked: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for cand in candidates:
        clean = cand.strip()
        key = clean.lower()
        if not clean or key in seen:
            continue
        seen.add(key)
        score = None
        if zf is not None:
            try:
                score = round(float(zf(clean, lang)), 2)
            except Exception:
                score = None
        ranked.append({"word": clean, "zipf": score})

    if zf is not None:
        ranked.sort(key=lambda item: (item["zipf"] is None, -(item["zipf"] or 0.0), len(item["word"])))
    else:
        ranked.sort(key=lambda item: (len(item["word"].split()), len(item["word"])))
    return ranked


def inflect_like(candidate_lemma: str, target_tag: str) -> str:
    """Optionally inflect a synonym to match the source token's Penn Treebank POS tag."""
    get_inflection = _lemminflect_fn()
    if get_inflection is None or not target_tag or " " in candidate_lemma:
        return candidate_lemma
    try:
        forms = get_inflection(candidate_lemma, tag=target_tag)
        if forms:
            return forms[0]
    except Exception:
        pass
    return candidate_lemma


def lookup_word(word: str, max_synonyms: int = 8) -> Dict[str, Any]:
    """
    Return meanings, synonyms (frequency-ranked when wordfreq is installed),
    antonyms, examples, POS, and curated simple-word equivalent for `word`.
    """
    clean = (word or "").strip()
    lower = clean.lower()
    if not clean:
        return {
            "word": "",
            "backends": dictionary_capabilities(),
            "zipf_frequency": None,
            "simple_replacement": None,
            "recommended_simple_synonyms": [],
            "entries": [],
            "similar_words": [],
        }

    dct = load_simple_word_dictionary()
    cw_entry = load_cloakwriter_csv().get(lower)
    simple_repl = dct["words"].get(lower) or dct["phrases"].get(lower)
    zipf = word_frequency_score(lower)

    entries: List[Dict[str, Any]] = []
    all_synonyms: List[str] = []

    if simple_repl:
        all_synonyms.append(simple_repl)

    if _wordnet_available():
        try:
            from nltk.corpus import wordnet as wn
            for synset in wn.synsets(lower):
                syns: set[str] = set()
                ants: set[str] = set()
                for lemma in synset.lemmas():
                    name = lemma.name().replace("_", " ")
                    if name.lower() != lower:
                        syns.add(name)
                    for ant in lemma.antonyms():
                        ants.add(ant.name().replace("_", " "))
                sorted_syns = sorted(syns)
                all_synonyms.extend(sorted_syns)
                entries.append({
                    "meaning": synset.definition(),
                    "synonyms": sorted_syns,
                    "antonyms": sorted(ants),
                    "examples": list(synset.examples()),
                    "part_of_speech": synset.pos(),
                })
        except Exception as err:
            logger.debug("WordNet lookup skipped (%s).", type(err).__name__)

    ranked = rank_by_simplicity(all_synonyms)
    # Prefer genuinely simpler/common words (zipf >= 3.5 when wordfreq is installed)
    recommended = [
        item["word"]
        for item in ranked
        if item["zipf"] is None or item["zipf"] >= 3.5
    ][:max_synonyms]

    # Similar words from offline curated dictionary via RapidFuzz when no WordNet entry found
    similar: List[str] = []
    if not entries and dct["words"]:
        matches = process.extract(lower, list(dct["words"].keys()), scorer=fuzz.ratio, limit=5)
        similar = [m[0] for m in matches if m[1] >= 70 and m[0] != lower]

    return {
        "word": clean,
        "backends": dictionary_capabilities(),
        "zipf_frequency": zipf,
        "simple_replacement": simple_repl,
        "cloakwriter_entry": cw_entry,
        "recommended_simple_synonyms": recommended,
        "entries": entries[:10],
        "similar_words": similar,
    }


def get_contextual_simple_synonym(
    word: str,
    context_sentence: str = "",
    min_zipf: float = 4.2,
) -> Optional[str]:
    """
    Return one conservative, high-frequency everyday synonym for `word`.
    Checks curated simple_words.json first, then cached WordNet + wordfreq ranking.
    Returns None when no clearly common, safe equivalent is available.
    """
    lower = (word or "").strip().lower()
    if not lower:
        return None

    dct = load_simple_word_dictionary()
    if lower in dct["words"]:
        return dct["words"][lower]

    if not _wordnet_available():
        return None

    target_pos: Optional[str] = None
    target_tag: Optional[str] = None
    nlp = _spacy_nlp()
    if nlp is not None and context_sentence:
        try:
            doc = nlp(context_sentence)
            for tok in doc:
                if tok.text.lower() == lower:
                    pos_map = {"NOUN": "n", "VERB": "v", "ADJ": "a", "ADV": "r"}
                    target_pos = pos_map.get(tok.pos_)
                    target_tag = tok.tag_
                    break
        except Exception:
            pass

    try:
        from nltk.corpus import wordnet as wn
        synsets = wn.synsets(lower, pos=target_pos) if target_pos else wn.synsets(lower)
        if not synsets:
            return None
        pool: List[str] = []
        for lemma in synsets[0].lemmas():
            cand = lemma.name().replace("_", " ")
            if cand.lower() != lower and " " not in cand and cand.isalpha():
                pool.append(cand)
        if not pool:
            return None
        ranked = rank_by_simplicity(pool)
        best = ranked[0]
        if best["zipf"] is not None and best["zipf"] < min_zipf:
            return None
        return inflect_like(best["word"], target_tag or "")
    except Exception:
        return None
