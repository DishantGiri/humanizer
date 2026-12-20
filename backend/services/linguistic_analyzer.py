"""Real linguistic analysis engine: lexical diversity (MTLD, MATTR, density), POS, NER, n-grams, structure."""

from __future__ import annotations

import logging
import re
import statistics
from collections import Counter
from functools import lru_cache
from typing import Any, Dict, List

from plain_language import WORDY, sentences as split_sentences_smart
from services.readability_analyzer import analyze_readability, strip_markdown_for_counting

logger = logging.getLogger(__name__)

FUNCTION_WORDS = {
    "the", "a", "an", "and", "or", "but", "nor", "yet", "so", "for",
    "in", "on", "at", "to", "from", "by", "with", "of", "as", "into",
    "about", "through", "between", "among", "under", "over", "after", "before",
    "during", "without", "against", "within", "upon", "around", "near",
    "is", "are", "was", "were", "be", "been", "being", "am",
    "have", "has", "had", "do", "does", "did",
    "will", "would", "shall", "should", "can", "could", "may", "might", "must",
    "i", "me", "my", "mine", "myself", "you", "your", "yours", "yourself",
    "he", "him", "his", "himself", "she", "her", "hers", "herself",
    "it", "its", "itself", "we", "us", "our", "ours", "ourselves",
    "they", "them", "their", "theirs", "themselves",
    "this", "that", "these", "those", "who", "whom", "whose", "which", "what",
    "if", "unless", "although", "though", "while", "when", "where", "because", "since",
    "not", "no", "never", "just", "also", "very", "too", "more", "most",
    "all", "each", "every", "any", "some", "such", "many", "much", "few",
    "there", "here", "then", "than", "only", "even", "still",
}

TRANSITION_WORDS = {
    "however", "therefore", "moreover", "furthermore", "additionally",
    "consequently", "meanwhile", "nevertheless", "nonetheless", "thus",
    "hence", "instead", "otherwise", "similarly", "likewise", "finally",
    "importantly", "notably", "overall", "ultimately",
}

AI_FORMULAIC_TRANSITIONS = {
    "furthermore", "moreover", "additionally", "in conclusion", "to sum up",
    "in summary", "importantly", "notably", "consequently",
}

PASSIVE_RE = re.compile(
    r"\b(?:is|are|was|were|be|been|being|get|gets|got|gotten)\s+"
    r"(?:(?:not|never|also|often|usually|widely|\w+ly)\s+){0,3}"
    r"(?:\w+ed|written|driven|given|taken|spoken|chosen|broken|stolen|known|shown|"
    r"grown|thrown|worn|torn|sworn|born|borne|drawn|withdrawn|flown|blown|frozen|"
    r"hidden|ridden|bitten|eaten|beaten|forgotten|gotten|proven|shaken|mistaken|"
    r"undertaken|awoken|made|sent|built|bought|sold|seen|found|held|kept|left|"
    r"lost|paid|put|read|run|said|set|told|thought|understood)\b",
    re.IGNORECASE,
)

PRONOUNS = {
    "i", "me", "my", "mine", "myself", "you", "your", "yours", "yourself",
    "he", "him", "his", "himself", "she", "her", "hers", "herself",
    "it", "its", "itself", "we", "us", "our", "ours", "ourselves",
    "they", "them", "their", "theirs", "themselves", "who", "whom", "whose",
    "which", "what", "this", "that", "these", "those",
}
DETERMINERS = {"the", "a", "an", "this", "that", "these", "those", "each", "every", "some", "any", "no", "all", "both", "many", "few", "several"}
AUXILIARIES = {"is", "are", "was", "were", "be", "been", "being", "am", "have", "has", "had", "do", "does", "did", "will", "would", "shall", "should", "can", "could", "may", "might", "must"}
PREPOSITIONS = {"in", "on", "at", "to", "from", "by", "with", "of", "as", "for", "into", "about", "through", "between", "among", "under", "over", "after", "before", "during", "without", "against", "within", "upon", "around", "near"}
CONJUNCTIONS = {"and", "or", "but", "nor", "yet", "so", "if", "unless", "although", "though", "while", "when", "where", "because", "since", "whether"}
ADVERBS = {"not", "never", "always", "often", "usually", "rarely", "sometimes", "just", "also", "very", "too", "only", "even", "still", "already", "soon", "now", "then", "here", "there", "however", "therefore", "moreover", "furthermore", "instead"}

_SKIP_ENTITY_WORDS = {
    "The", "A", "An", "In", "On", "At", "To", "From", "By", "With", "For", "Of",
    "As", "If", "When", "While", "Although", "Though", "Because", "Since", "But",
    "And", "Or", "So", "Yet", "Nor", "Not", "However", "Therefore", "Moreover",
    "Furthermore", "Additionally", "Meanwhile", "Instead", "Finally", "Overall",
    "Consequently", "Nevertheless", "Nonetheless", "First", "Second", "Third",
    "Yes", "No", "This", "That", "These", "Those", "It", "They", "We", "You", "He", "She",
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
    "January", "February", "March", "April", "May", "June", "July", "August",
    "September", "October", "November", "December",
}


@lru_cache(maxsize=1)
def get_spacy_nlp():
    """Load spaCy model once per worker when available, without network downloads at request time."""
    try:
        import spacy
        for model_name in ("en_core_web_sm", "en_core_web_trf"):
            try:
                return spacy.load(model_name)
            except Exception:
                continue
    except Exception:
        pass
    return None


def compute_mtld(words: List[str], threshold: float = 0.72) -> float:
    """
    Compute McCarthy & Jarvis (2010) bidirectional MTLD (Measure of Textual Lexical Diversity).
    Handles short documents cleanly without synthetic padding.
    """
    if len(words) < 10:
        return round(len(set(words)) / max(1, len(words)) * 10.0, 2) if words else 0.0

    try:
        from lexicalrichness import LexicalRichness
        lex = LexicalRichness(" ".join(words), preprocessor=None, tokenizer=lambda s: s.split())
        if lex.words >= 10:
            val = float(lex.mtld(threshold=threshold))
            if val > 0:
                return round(val, 2)
    except Exception:
        pass

    def _one_direction(seq: List[str]) -> float:
        factors = 0.0
        types: set[str] = set()
        token_count = 0
        for tok in seq:
            types.add(tok)
            token_count += 1
            ttr = len(types) / token_count
            if ttr <= threshold:
                factors += 1.0
                types.clear()
                token_count = 0
        if token_count > 0:
            ttr = len(types) / token_count
            if ttr < 1.0:
                factors += (1.0 - ttr) / max(1.0 - threshold, 1e-6)
        if factors == 0.0:
            return float(len(seq))
        return len(seq) / factors

    forward = _one_direction(words)
    backward = _one_direction(list(reversed(words)))
    return round((forward + backward) / 2.0, 2)


def compute_mattr(words: List[str], window: int = 50) -> float:
    """Compute Moving-Average Type-Token Ratio (MATTR) with adaptive window for short texts."""
    n = len(words)
    if n == 0:
        return 0.0
    effective_window = min(window, n)
    if effective_window <= 1:
        return 1.0

    try:
        from lexicalrichness import LexicalRichness
        lex = LexicalRichness(" ".join(words), preprocessor=None, tokenizer=lambda s: s.split())
        if lex.words >= effective_window:
            return round(float(lex.mattr(window_size=effective_window)), 4)
    except Exception:
        pass

    counts = Counter(words[:effective_window])
    ttrs = [len(counts) / effective_window]
    for i in range(effective_window, n):
        out_w = words[i - effective_window]
        in_w = words[i]
        counts[out_w] -= 1
        if counts[out_w] <= 0:
            del counts[out_w]
        counts[in_w] += 1
        ttrs.append(len(counts) / effective_window)
    return round(sum(ttrs) / len(ttrs), 4)


def _heuristic_pos_tag(word: str, is_capitalized: bool) -> str:
    w = word.lower()
    if w.isdigit() or re.fullmatch(r"\d+(?:[.,:/-]\d+)*%?", w):
        return "NUM"
    if w in DETERMINERS:
        return "DET"
    if w in PRONOUNS:
        return "PRON"
    if w in AUXILIARIES:
        return "AUX"
    if w in PREPOSITIONS:
        return "ADP"
    if w in CONJUNCTIONS:
        return "CCONJ"
    if w in ADVERBS or (w.endswith("ly") and len(w) > 4):
        return "ADV"
    if is_capitalized and w not in FUNCTION_WORDS:
        return "PROPN"
    if w.endswith(("able", "ible", "ous", "ful", "less", "ive", "al", "ic", "ary", "ory")):
        return "ADJ"
    if w.endswith(("ing", "ed", "ize", "ise", "ify", "ate")):
        return "VERB"
    return "NOUN"


def extract_named_entities(text: str, doc: Any = None) -> List[Dict[str, str]]:
    """Extract named entities via spaCy when available, else rule-based entity extraction."""
    entities: List[Dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    if doc is not None:
        for ent in doc.ents:
            key = (ent.text.strip(), ent.label_)
            if key[0] and key not in seen:
                seen.add(key)
                entities.append({"text": key[0], "label": ent.label_})
        if entities:
            return entities[:50]

    # Dates & percentages & money
    for m in re.finditer(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2}(?:,\s*\d{4})?|\b(?:19|20)\d{2}\b", text):
        val = m.group(0).strip()
        if (val, "DATE") not in seen:
            seen.add((val, "DATE"))
            entities.append({"text": val, "label": "DATE"})

    for m in re.finditer(r"(?:[$£€]\d[\d,.]*(?:\s*(?:million|billion|thousand))?|\b\d+(?:\.\d+)?%)", text, re.I):
        val = m.group(0).strip()
        label = "PERCENT" if "%" in val else "MONEY"
        if (val, label) not in seen:
            seen.add((val, label))
            entities.append({"text": val, "label": label})

    # Multi-word capitalized phrases and acronyms
    for m in re.finditer(r"\b(?:[A-Z]{2,}(?:\s+[A-Z0-9]{2,})*|[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\b", text):
        val = m.group(0).strip()
        if val in _SKIP_ENTITY_WORDS:
            continue
        label = "ORG" if val.isupper() else "ENTITY"
        if (val, label) not in seen:
            seen.add((val, label))
            entities.append({"text": val, "label": label})

    # Single capitalized words strictly inside sentences (not sentence-initial)
    for sent in split_sentences_smart(text):
        tokens = sent.split()
        for idx, raw_tok in enumerate(tokens):
            if idx == 0:
                continue
            tok = raw_tok.strip(".,;:!?\"'()[]{}")
            if not tok or tok in _SKIP_ENTITY_WORDS:
                continue
            if re.fullmatch(r"[A-Z][a-zA-Z0-9'-]{1,}", tok):
                if not any(e["text"] == tok or tok in e["text"].split() for e in entities):
                    seen.add((tok, "PROPN"))
                    entities.append({"text": tok, "label": "PROPN"})

    return entities[:50]


def analyze_linguistics(text: str, is_markdown: bool = False) -> Dict[str, Any]:
    """
    Compute comprehensive real linguistic metrics for a document.
    Handles short documents gracefully without simulated or placeholder metrics.
    """
    if not text or not text.strip():
        return {
            "word_count": 0,
            "raw_word_count": 0,
            "character_count": 0,
            "sentence_count": 0,
            "paragraph_count": 0,
            "short_document": True,
            "sentence_length_distribution": {"min": 0, "max": 0, "mean": 0.0, "median": 0.0, "stdev": 0.0, "cv": 0.0, "lengths": [], "buckets": {"short_1_8": 0, "medium_9_20": 0, "long_21_plus": 0}},
            "vocabulary_diversity": {"ttr": 0.0, "mtld": 0.0, "mattr": 0.0, "unique_words": 0},
            "lexical_density": 0.0,
            "repeated_words": [],
            "repeated_ngrams": [],
            "sentence_opening_repetition": {"repeated_first_words": [], "repeated_two_word_openings": [], "repetition_rate": 0.0},
            "pos_distribution": {},
            "passive_voice": {"count": 0, "percentage": 0.0},
            "readability": analyze_readability(""),
            "paragraph_structure": {"count": 0, "avg_words": 0.0, "lengths": [], "single_sentence_paragraphs": 0},
            "redundant_expressions": [],
            "transition_usage": {"total": 0, "formulaic_count": 0, "transitions": {}},
            "named_entities": [],
            "has_spacy": False,
        }

    prose = strip_markdown_for_counting(text) if is_markdown else text
    raw_words = re.findall(r"[^\W_]+(?:['’][^\W_]+)*", prose)
    words = [w.lower() for w in raw_words]
    word_count = len(words)

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", prose.strip()) if p.strip()]
    if not paragraphs:
        paragraphs = [p.strip() for p in prose.splitlines() if p.strip()]

    sents: List[str] = []
    for para in paragraphs:
        for line in para.splitlines():
            if line.strip():
                sents.extend(split_sentences_smart(line.strip()))
    sents = [s for s in sents if s.strip()]
    if not sents and prose.strip():
        sents = [prose.strip()]

    sent_lengths = [len(re.findall(r"\S*[^\W_]\S*", s)) for s in sents]
    sent_lengths = [n for n in sent_lengths if n > 0] or ([word_count] if word_count else [])
    sent_count = len(sent_lengths)

    mean_len = round(sum(sent_lengths) / max(1, sent_count), 1)
    median_len = round(float(statistics.median(sent_lengths)), 1) if sent_lengths else 0.0
    stdev_len = round(statistics.stdev(sent_lengths), 1) if len(sent_lengths) > 1 else 0.0
    cv_len = round(stdev_len / max(mean_len, 1.0), 2)

    buckets = {
        "short_1_8": sum(1 for n in sent_lengths if n <= 8),
        "medium_9_20": sum(1 for n in sent_lengths if 9 <= n <= 20),
        "long_21_plus": sum(1 for n in sent_lengths if n >= 21),
    }

    # Vocabulary diversity: TTR, MTLD, MATTR
    unique_words = len(set(words))
    ttr = round(unique_words / max(1, word_count), 3)
    mtld = compute_mtld(words)
    mattr = compute_mattr(words)

    # Repeated content words & n-grams (2-4 grams)
    content_words = [w for w in words if w not in FUNCTION_WORDS and len(w) > 2]
    repeated_words = [
        {"word": w, "count": c}
        for w, c in Counter(content_words).most_common(10)
        if c >= 3
    ]

    ngram_items: List[str] = []
    for n in (2, 3, 4):
        for i in range(len(words) - n + 1):
            slice_w = words[i : i + n]
            if not all(w in FUNCTION_WORDS for w in slice_w):
                ngram_items.append(" ".join(slice_w))
    repeated_ngrams = [
        {"phrase": p, "count": c}
        for p, c in Counter(ngram_items).most_common(12)
        if c >= 2
    ]

    # Sentence opening repetition
    first_words: List[str] = []
    two_word_openings: List[str] = []
    for s in sents:
        s_words = re.findall(r"[^\W_]+(?:['’][^\W_]+)*", s.lower())
        if s_words:
            first_words.append(s_words[0])
        if len(s_words) >= 2:
            two_word_openings.append(" ".join(s_words[:2]))

    rep_first = [{"word": w, "count": c} for w, c in Counter(first_words).most_common(5) if c >= 2]
    rep_two = [{"phrase": p, "count": c} for p, c in Counter(two_word_openings).most_common(5) if c >= 2]
    repeated_opening_excess = sum(c - 1 for _, c in Counter(first_words).items() if c >= 2)
    opening_rep_rate = round(repeated_opening_excess / max(1, sent_count), 3)

    # spaCy POS, lexical density, passive voice, entities (with real deterministic fallback)
    nlp = get_spacy_nlp()
    pos_counts: Dict[str, int] = {}
    has_spacy = nlp is not None
    doc = nlp(prose) if nlp is not None else None

    if doc is not None:
        content_pos = {"NOUN", "VERB", "ADJ", "ADV", "PROPN"}
        content_tok_count = 0
        total_alpha_tok = 0
        for tok in doc:
            if tok.is_space or tok.is_punct:
                continue
            pos_counts[tok.pos_] = pos_counts.get(tok.pos_, 0) + 1
            total_alpha_tok += 1
            if tok.pos_ in content_pos:
                content_tok_count += 1
        lexical_density = round(content_tok_count / max(1, total_alpha_tok), 3)

        spacy_sents = list(doc.sents)
        passive_count = sum(1 for s in spacy_sents if any(t.dep_ in ("auxpass", "nsubjpass", "agent") for t in s))
        passive_pct = round(100.0 * passive_count / max(1, len(spacy_sents)), 1)
    else:
        for tok in raw_words:
            pos = _heuristic_pos_tag(tok, tok[:1].isupper())
            pos_counts[pos] = pos_counts.get(pos, 0) + 1
        content_tok_count = sum(1 for w in words if w not in FUNCTION_WORDS)
        lexical_density = round(content_tok_count / max(1, word_count), 3)
        passive_count = sum(1 for s in sents if PASSIVE_RE.search(s))
        passive_pct = round(100.0 * passive_count / max(1, sent_count), 1)

    named_entities = extract_named_entities(prose, doc=doc)

    # Paragraph structure
    para_word_counts = [len(re.findall(r"\S*[^\W_]\S*", p)) for p in paragraphs]
    single_sent_paras = sum(1 for p in paragraphs if len(split_sentences_smart(p)) <= 1)

    # Redundant expressions
    redundant_matches = [m.group(0) for m in WORDY.finditer(prose)]
    redundant_summary = [
        {"phrase": p, "count": c}
        for p, c in Counter(m.lower() for m in redundant_matches).most_common(10)
    ]

    # Transition usage
    transition_counts: Dict[str, int] = {}
    formulaic_count = 0
    lower_prose = prose.lower()
    for t in TRANSITION_WORDS:
        cnt = len(re.findall(rf"\b{re.escape(t)}\b", lower_prose))
        if cnt > 0:
            transition_counts[t] = cnt
            if t in AI_FORMULAIC_TRANSITIONS:
                formulaic_count += cnt
    for multi in ("in conclusion", "to sum up", "in summary"):
        cnt = len(re.findall(rf"\b{re.escape(multi)}\b", lower_prose))
        if cnt > 0:
            transition_counts[multi] = cnt
            formulaic_count += cnt

    readability = analyze_readability(text, is_markdown=is_markdown)

    return {
        "word_count": readability["word_count"],
        "raw_word_count": readability["raw_word_count"],
        "character_count": len(text),
        "sentence_count": sent_count,
        "paragraph_count": len(paragraphs),
        "short_document": word_count < 60,
        "sentence_length_distribution": {
            "min": min(sent_lengths) if sent_lengths else 0,
            "max": max(sent_lengths) if sent_lengths else 0,
            "mean": mean_len,
            "median": median_len,
            "stdev": stdev_len,
            "cv": cv_len,
            "lengths": sent_lengths,
            "buckets": buckets,
        },
        "vocabulary_diversity": {
            "ttr": ttr,
            "mtld": mtld,
            "mattr": mattr,
            "unique_words": unique_words,
        },
        "lexical_density": lexical_density,
        "repeated_words": repeated_words,
        "repeated_ngrams": repeated_ngrams,
        "sentence_opening_repetition": {
            "repeated_first_words": rep_first,
            "repeated_two_word_openings": rep_two,
            "repetition_rate": opening_rep_rate,
        },
        "pos_distribution": pos_counts,
        "passive_voice": {
            "count": passive_count,
            "percentage": passive_pct,
        },
        "readability": readability,
        "paragraph_structure": {
            "count": len(paragraphs),
            "avg_words": round(sum(para_word_counts) / max(1, len(paragraphs)), 1),
            "lengths": para_word_counts,
            "single_sentence_paragraphs": single_sent_paras,
        },
        "redundant_expressions": redundant_summary,
        "transition_usage": {
            "total": sum(transition_counts.values()),
            "formulaic_count": formulaic_count,
            "transitions": transition_counts,
        },
        "named_entities": named_entities,
        "has_spacy": has_spacy,
    }
