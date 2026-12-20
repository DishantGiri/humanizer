"""
Text Analyzer module.
Computes metrics on input text: word count, readability, vocabulary diversity, etc.
"""

import math
import re
import statistics
from collections import Counter
from dataclasses import asdict, dataclass, field

from markdown_handler import has_markdown_syntax
from services.grammar_checker import find_grammar_issues
from services.linguistic_analyzer import (
    PASSIVE_RE,
    analyze_linguistics,
)
from services.readability_analyzer import (
    _has_cmudict as _has_pronunciations,
    count_prose_words,
    count_syllables_fallback as _count_syllables_fallback,
    flesch_reading_ease_safe as _flesch_reading_ease_safe,
    readability_label as _readability_label,
)


@dataclass
class TextStats:
    """Container for all text analysis metrics."""
    word_count: int = 0
    raw_word_count: int = 0
    character_count: int = 0
    sentence_count: int = 0
    paragraph_count: int = 0
    avg_sentence_length: float = 0.0
    sentence_len_stdev: float = 0.0
    burstiness_score: float = 0.0
    readability_score: float = 0.0
    readability_grade: str = ""
    flesch_kincaid_grade: float = 0.0
    gunning_fog: float = 0.0
    grammar_score: float = 100.0
    grammar_issues_count: int = 0
    vocabulary_diversity: float = 0.0
    mtld: float = 0.0
    mattr: float = 0.0
    lexical_density: float = 0.0
    hedging_count: int = 0
    predictable_patterns_count: int = 0
    repeated_words: list[dict] = None
    repeated_phrases: list[dict] = None
    passive_voice_count: int = 0
    reading_time_seconds: int = 0
    sentence_lengths: list[int] = field(default_factory=list)
    passive_sentence_percent: float = 0.0
    grammar_issues: list[dict] = field(default_factory=list)
    sentence_opening_repetition: dict = field(default_factory=dict)
    pos_distribution: dict = field(default_factory=dict)
    named_entities: list[dict] = field(default_factory=list)
    redundant_expressions: list[dict] = field(default_factory=list)
    transition_usage: dict = field(default_factory=dict)
    paragraph_structure: dict = field(default_factory=dict)
    short_document: bool = False

    def __post_init__(self):
        if self.repeated_words is None:
            self.repeated_words = []
        if self.repeated_phrases is None:
            self.repeated_phrases = []

    def to_dict(self) -> dict:
        return asdict(self)


STOP_WORDS = {
    "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "is", "it", "was", "are", "were", "be",
    "been", "being", "have", "has", "had", "do", "does", "did", "will",
    "would", "could", "should", "may", "might", "shall", "can", "this",
    "that", "these", "those", "i", "you", "he", "she", "we", "they",
    "me", "him", "her", "us", "them", "my", "your", "his", "its", "our",
    "their", "not", "no", "as", "if", "so", "than", "then", "just",
    "also", "very", "too", "more", "most", "all", "each", "every",
    "any", "some", "such", "into", "about", "up", "out", "when",
}

PASSIVE_PATTERN = PASSIVE_RE

HEDGING_PATTERN = re.compile(
    r"\b(?:suggests?|appears?|seems?|tends? to|it is believed|arguably|points? to|indicates?|perhaps|might)\b",
    re.IGNORECASE,
)

FORMULAIC_PATTERN_REGEXES = [
    re.compile(r"\b(?:furthermore|in conclusion|moreover|additionally|to sum up|in summary|importantly|notably|consequently)\b", re.IGNORECASE),
    re.compile(r"\b(?:ultimately,\s+this\s+(?:shows|highlights|demonstrates)|in\s+the\s+final\s+analysis|all\s+in\s+all,\s+it\s+is\s+clear)\b", re.IGNORECASE),
    re.compile(r"\b[a-zA-Z'-]+,\s+[a-zA-Z'-]+,\s+and\s+[a-zA-Z'-]+\b", re.IGNORECASE),
]


def _split_sentences(text: str) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    return [s for s in sentences if s.strip()]


def _get_words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:['’][^\W_]+)*", text.lower())


def _find_repeated_words(words: list[str], min_count: int = 3) -> list[dict]:
    content_words = [w for w in words if w not in STOP_WORDS and len(w) > 2]
    counts = Counter(content_words)
    return [
        {"word": word, "count": count}
        for word, count in counts.most_common(10)
        if count >= min_count
    ]


def _find_repeated_phrases(text: str, min_count: int = 2) -> list[dict]:
    words = _get_words(text)
    phrases: list[str] = []
    for n in (2, 3):
        for i in range(len(words) - n + 1):
            if not all(w in STOP_WORDS for w in words[i : i + n]):
                phrases.append(" ".join(words[i : i + n]))
    counts = Counter(phrases)
    return [
        {"phrase": phrase, "count": count}
        for phrase, count in counts.most_common(10)
        if count >= min_count
    ]


def grammar_issues(text: str) -> list[dict]:
    """Conservative English checks with actionable excerpts."""
    return find_grammar_issues(text, use_languagetool=False)


def calculate_grammar_score(text: str) -> tuple[float, int]:
    count = len(grammar_issues(text))
    return max(25.0, 100.0 - count * 6), count


def analyze(text: str, is_markdown: bool | None = None) -> TextStats:
    """Run full real linguistic and readability analysis on the provided text."""
    if not text or not text.strip():
        return TextStats()

    md = has_markdown_syntax(text) if is_markdown is None else is_markdown
    ling = analyze_linguistics(text, is_markdown=md)

    words = _get_words(text)
    sentences = _split_sentences(text)
    sentence_count = max(len(sentences), 1)
    sentence_lens = ling["sentence_length_distribution"]["lengths"] or [len(s.split()) for s in sentences]
    short_sentences = sum(1 for l in sentence_lens if l <= 7)
    burstiness_score = round(short_sentences / max(1, len(sentence_lens)), 2)

    flags = grammar_issues(text)
    grammar_score = max(25.0, 100.0 - 6 * len(flags))
    readability_info = ling["readability"]
    vocab = ling["vocabulary_diversity"]

    hedging_count = len(HEDGING_PATTERN.findall(text))
    predictable_count = sum(len(pat.findall(text)) for pat in FORMULAIC_PATTERN_REGEXES)
    word_count = ling["word_count"] if ling["word_count"] > 0 else count_prose_words(text, is_markdown=md)

    return TextStats(
        word_count=word_count,
        raw_word_count=ling["raw_word_count"],
        character_count=len(text),
        sentence_count=ling["sentence_count"],
        paragraph_count=ling["paragraph_count"],
        avg_sentence_length=ling["sentence_length_distribution"]["mean"],
        sentence_len_stdev=ling["sentence_length_distribution"]["stdev"],
        burstiness_score=burstiness_score,
        readability_score=readability_info["flesch_reading_ease"],
        readability_grade=readability_info["readability_grade"],
        flesch_kincaid_grade=readability_info["flesch_kincaid_grade"],
        gunning_fog=readability_info["gunning_fog"],
        grammar_score=grammar_score,
        grammar_issues_count=len(flags),
        grammar_issues=flags[:50],
        sentence_lengths=sentence_lens,
        passive_sentence_percent=ling["passive_voice"]["percentage"],
        vocabulary_diversity=vocab["ttr"],
        mtld=vocab["mtld"],
        mattr=vocab["mattr"],
        lexical_density=ling["lexical_density"],
        hedging_count=hedging_count,
        predictable_patterns_count=predictable_count,
        repeated_words=ling["repeated_words"],
        repeated_phrases=ling["repeated_ngrams"],
        passive_voice_count=ling["passive_voice"]["count"],
        reading_time_seconds=readability_info["reading_time_seconds"] or max(1, math.ceil(word_count / 200 * 60)),
        sentence_opening_repetition=ling["sentence_opening_repetition"],
        pos_distribution=ling["pos_distribution"],
        named_entities=ling["named_entities"],
        redundant_expressions=ling["redundant_expressions"],
        transition_usage=ling["transition_usage"],
        paragraph_structure=ling["paragraph_structure"],
        short_document=ling["short_document"],
    )
