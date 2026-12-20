"""
Text Analyzer module.
Computes metrics on input text: word count, readability, vocabulary diversity, etc.
"""

import re
import math
from collections import Counter
from dataclasses import dataclass, asdict, field
from functools import lru_cache

import textstat


@dataclass
class TextStats:
    """Container for all text analysis metrics."""
    word_count: int = 0
    character_count: int = 0
    sentence_count: int = 0
    paragraph_count: int = 0
    avg_sentence_length: float = 0.0
    sentence_len_stdev: float = 0.0
    burstiness_score: float = 0.0
    readability_score: float = 0.0
    readability_grade: str = ""
    grammar_score: float = 100.0
    grammar_issues_count: int = 0
    vocabulary_diversity: float = 0.0
    hedging_count: int = 0
    predictable_patterns_count: int = 0
    repeated_words: list[dict] = None
    repeated_phrases: list[dict] = None
    passive_voice_count: int = 0
    reading_time_seconds: int = 0
    sentence_lengths: list[int] = field(default_factory=list)
    passive_sentence_percent: float = 0.0
    grammar_issues: list[dict] = field(default_factory=list)

    def __post_init__(self):
        if self.repeated_words is None:
            self.repeated_words = []
        if self.repeated_phrases is None:
            self.repeated_phrases = []

    def to_dict(self) -> dict:
        return asdict(self)


# ── Stop words to exclude from repeated-word analysis ───────────────────────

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

# ── Passive voice detection patterns ───────────────────────────────────────

PASSIVE_PATTERN = re.compile(
    r'\b(?:is|are|was|were|be|been|being)\s+'
    r'(?:(?:not|never|also|\w+ly)\s+){0,3}'
    r'(?:\w+ed|written|driven|given|taken|spoken|chosen|broken|stolen|known|shown|grown|thrown|worn|torn|sworn|born|borne|drawn|withdrawn|flown|blown|frozen|hidden|ridden|bitten|eaten|beaten|forgotten|gotten|proven|shaken|mistaken|undertaken|awoken|made|sent|built|bought|sold|seen)\b',
    re.IGNORECASE,
)


def _split_sentences(text: str) -> list[str]:
    """Split text into sentences using a simple regex."""
    sentences = re.split(r'(?<=[.!?])\s+', text.strip())
    return [s for s in sentences if s.strip()]


def _get_words(text: str) -> list[str]:
    """Extract lowercase words from text."""
    return re.findall(r"[^\W_]+(?:['’][^\W_]+)*", text.lower())


def _find_repeated_words(words: list[str], min_count: int = 3) -> list[dict]:
    """Find content words that appear frequently."""
    content_words = [w for w in words if w not in STOP_WORDS and len(w) > 2]
    counts = Counter(content_words)
    return [
        {"word": word, "count": count}
        for word, count in counts.most_common(10)
        if count >= min_count
    ]


def _find_repeated_phrases(text: str, min_count: int = 2) -> list[dict]:
    """Find 2-3 word phrases that repeat."""
    words = _get_words(text)
    phrases: list[str] = []
    for n in (2, 3):
        for i in range(len(words) - n + 1):
            phrase = " ".join(words[i : i + n])
            # skip if entirely stop words
            if not all(w in STOP_WORDS for w in words[i : i + n]):
                phrases.append(phrase)

    counts = Counter(phrases)
    return [
        {"phrase": phrase, "count": count}
        for phrase, count in counts.most_common(10)
        if count >= min_count
    ]


def _readability_label(score: float) -> str:
    """Convert Flesch Reading Ease score to a human label."""
    if score >= 90:
        return "Very Easy"
    elif score >= 80:
        return "Easy"
    elif score >= 70:
        return "Fairly Easy"
    elif score >= 60:
        return "Standard"
    elif score >= 50:
        return "Fairly Difficult"
    elif score >= 30:
        return "Difficult"
    else:
        return "Very Difficult"


def grammar_issues(text: str) -> list[dict]:
    """Conservative English checks. Keep a short excerpt so each flag is actionable."""
    issues = []
    sentences = _split_sentences(text)
    fragment_patterns = [
        # Preposition/verb before period followed by word: 'into. Individual', 'adds. Up'
        r'\b(into|with|from|about|through|under|over|upon|at|by|to|for|of|as|how|even|between|among|than|adds|takes|sets|turns|points)\.\s+[A-Za-z]',
        # Mid-sentence period before non-proper lowercase word
        r'(\b\w{2,})\.\s+([a-z])',
        # Dangling participial: 'tasks. Freeing'
        r'\b\w{2,}\.\s+(?:Freeing|Providing|Highlighting|Leading|Making|Resulting|Creating|Allowing|Pinpointing|Offering|Helping)\b',
        # Relative pronoun fragment: 'number. That expanded'
        r'\b\w{2,}\.\s+(?:That|Which|Who|Whom|Whose|Where)\s+(?:expanded|was|were|had|is|are|could|would|should|resulted|showed|made)\b',
        # Duplicate or misplaced punctuation
        r'\.{2,}|,,+|\s+[,.;:!?]|\.\s*,',
    ]

    messages = [
        "Check whether the sentence ends too early.",
        "Check capitalization at the start of this sentence.",
        "Check whether the second clause needs a subject.",
        "Check the relative clause for a missing main clause.",
        "Review the spacing or repeated punctuation.",
    ]
    rules = list(zip(fragment_patterns, messages)) + [
        (r"(?i)\b(the|a|an|is|are|was|were|to|of|and|in|for|with|on)\s+\1\b", "Remove the repeated word if unintended."),
        (r"(?i)\b(?:they|we|you) (?:is|has|does)\b|\b(?:he|she|it) (?:are|have|do)\b",
         "Check subject and verb agreement."),
        (r"(?i)\b(?:teh|recieve|seperate|occured|definately|grammer)\b", "Check the spelling of this word."),
    ]
    for pattern, message in rules:
        for match in re.finditer(pattern, text):
            issues.append({"excerpt": text[max(0, match.start()-18):match.end()+18].strip(),
                           "message": message, "offset": match.start()})
    for sentence in sentences:
        words = sentence.split()
        if len(words) <= 3 and words and words[0].lower() in (
            "that", "which", "who", "where", "because", "although", "freeing", "providing"
        ):
            issues.append({"excerpt": sentence, "message": "Check for a sentence fragment.",
                           "offset": text.find(sentence)})
    return sorted(issues, key=lambda issue: issue["offset"])


def calculate_grammar_score(text: str) -> tuple[float, int]:
    count = len(grammar_issues(text))
    return max(25.0, 100.0 - count * 6), count


# ── Hedging & Predictable Pattern Detection ─────────────────────────────────

HEDGING_PATTERN = re.compile(
    r'\b(?:suggests?|appears?|seems?|tends? to|it is believed|arguably|points? to|indicates?|perhaps|might)\b',
    re.IGNORECASE,
)

FORMULAIC_PATTERN_REGEXES = [
    re.compile(r'\b(?:furthermore|in conclusion|moreover|additionally|to sum up|in summary|importantly|notably|consequently)\b', re.IGNORECASE),
    re.compile(r'\b(?:ultimately,\s+this\s+(?:shows|highlights|demonstrates)|in\s+the\s+final\s+analysis|all\s+in\s+all,\s+it\s+is\s+clear)\b', re.IGNORECASE),
    re.compile(r'\b[a-zA-Z\'-]+,\s+[a-zA-Z\'-]+,\s+and\s+[a-zA-Z\'-]+\b', re.IGNORECASE),
]


def _count_syllables_fallback(word: str) -> int:
    """Pure-Python heuristic syllable counter when NLTK cmudict is unavailable."""
    w = re.sub(r'[^a-z]', '', word.lower())
    if not w:
        return 0
    if len(w) <= 3:
        return 1
    w = re.sub(r'(?:[^laeiouy]es|ed|[^laeiouy]e)$', '', w)
    w = re.sub(r'^y', '', w)
    groups = re.findall(r'[aeiouy]{1,2}', w)
    return max(1, len(groups))


@lru_cache(maxsize=1)
def _has_pronunciations() -> bool:
    """Avoid triggering a dictionary download on each rewrite in offline deployments."""
    try:
        import nltk
        nltk.data.find("corpora/cmudict")
        return True
    except (ImportError, LookupError, OSError):
        return False


def _flesch_reading_ease_safe(text: str, words: list[str], sentence_count: int) -> float:
    """Compute Flesch Reading Ease via textstat with an offline fallback."""
    if _has_pronunciations():
        try:
            return float(textstat.flesch_reading_ease(text))
        except (LookupError, OSError, ValueError):
            pass
    if not words:
        return 0.0
    total_syllables = sum(_count_syllables_fallback(w) for w in words)
    asl = len(words) / max(1, sentence_count)
    asw = total_syllables / len(words)
    return 206.835 - 1.015 * asl - 84.6 * asw


def analyze(text: str) -> TextStats:
    """
    Run full analysis on the provided text and return a TextStats object.
    """
    if not text or not text.strip():
        return TextStats()

    import statistics

    words = _get_words(text)
    sentences = _split_sentences(text)
    paragraphs = [p for p in text.split("\n") if p.strip()]

    word_count = len(words)
    sentence_count = max(len(sentences), 1)
    avg_sentence_length = round(word_count / sentence_count, 1)

    # Sentence length standard deviation & burstiness ratio
    sentence_lens = [len(s.split()) for s in sentences]
    sentence_len_stdev = round(statistics.stdev(sentence_lens), 1) if len(sentence_lens) > 1 else 0.0
    short_sentences = sum(1 for l in sentence_lens if l <= 7)
    burstiness_score = round(short_sentences / sentence_count, 2)

    # Readability via textstat with offline fallback
    readability = _flesch_reading_ease_safe(text, words, sentence_count)
    readability = max(0.0, min(100.0, readability))

    # Grammar score calculation
    flags = grammar_issues(text)
    grammar_score = max(25.0, 100.0 - 6 * len(flags))

    # Vocabulary diversity
    unique_words = set(words)
    diversity = round(len(unique_words) / max(word_count, 1), 3)

    # Hedging count (epistemic modesty vs overconfidence)
    hedging_count = len(HEDGING_PATTERN.findall(text))

    # Predictable pattern count (robotic transitions, tricolons, ending summaries)
    predictable_count = sum(len(pat.findall(text)) for pat in FORMULAIC_PATTERN_REGEXES)

    # Passive voice
    passive_matches = PASSIVE_PATTERN.findall(text)

    # Reading time (avg 200 wpm)
    reading_time_seconds = max(1, math.ceil(word_count / 200 * 60))

    return TextStats(
        word_count=word_count,
        character_count=len(text),
        sentence_count=sentence_count,
        paragraph_count=len(paragraphs),
        avg_sentence_length=avg_sentence_length,
        sentence_len_stdev=sentence_len_stdev,
        burstiness_score=burstiness_score,
        readability_score=round(readability, 1),
        readability_grade=_readability_label(readability),
        grammar_score=grammar_score,
        grammar_issues_count=len(flags),
        grammar_issues=flags[:50],
        sentence_lengths=sentence_lens,
        passive_sentence_percent=round(100 * sum(bool(PASSIVE_PATTERN.search(s)) for s in sentences) / sentence_count, 1),
        vocabulary_diversity=diversity,
        hedging_count=hedging_count,
        predictable_patterns_count=predictable_count,
        repeated_words=_find_repeated_words(words),
        repeated_phrases=_find_repeated_phrases(text),
        passive_voice_count=len(passive_matches),
        reading_time_seconds=reading_time_seconds,
    )
