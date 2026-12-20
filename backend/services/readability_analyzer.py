"""Readability and consistent prose word-count analyzer."""

from __future__ import annotations

import math
import re
from functools import lru_cache
from typing import Any, Dict

import textstat


_CODE_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,}).*$", re.MULTILINE)
_TABLE_DELIM_RE = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*(?::?-{3,}:?\s*\|?)?\s*$", re.MULTILINE)
_HR_RE = re.compile(r"^\s{0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$", re.MULTILINE)


def strip_markdown_for_counting(text: str) -> str:
    """Convert Markdown formatting to readable prose without dropping actual content."""
    if not text:
        return ""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    # Remove fenced code delimiter lines while keeping code content lines
    cleaned = _CODE_FENCE_RE.sub("", cleaned)
    # Remove table separator rows and horizontal rules
    cleaned = _TABLE_DELIM_RE.sub("", cleaned)
    cleaned = _HR_RE.sub("", cleaned)
    # Convert images and links to visible label text only (exclude raw URLs from prose word count)
    cleaned = re.sub(r"!\[([^\]\n]*)\]\([^)\n]+\)", r"\1", cleaned)
    cleaned = re.sub(r"\[([^\]\n]+)\]\([^)\n]+\)", r"\1", cleaned)
    # Strip ATX headings, blockquotes, and list markers
    cleaned = re.sub(r"^\s{0,3}#{1,6}\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"^\s{0,3}(?:>\s*)+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"^\s*(?:[-*+•]|\d+[.)])\s+", "", cleaned, flags=re.MULTILINE)
    # Replace table pipes with spaces
    cleaned = cleaned.replace("|", " ")
    # Remove inline markdown wrappers
    cleaned = re.sub(r"(\*\*\*|\*\*|__|~~|`)", "", cleaned)
    cleaned = re.sub(r"(?<!\w)\*|\*(?!\w)", "", cleaned)
    cleaned = re.sub(r"(?<!\w)_|_(?!\w)", "", cleaned)
    return cleaned


def count_prose_words(text: str, is_markdown: bool = False) -> int:
    """Count words consistently with external rich-text editors."""
    if not text or not text.strip():
        return 0
    source = strip_markdown_for_counting(text) if is_markdown else text
    # Match whitespace-delimited tokens containing at least one alphanumeric character
    tokens = re.findall(r"\S*[^\W_]\S*", source)
    return len(tokens)


def count_syllables_fallback(word: str) -> int:
    """Pure-Python heuristic syllable counter when NLTK cmudict is unavailable."""
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    if len(w) <= 3:
        return 1
    w = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", w)
    w = re.sub(r"^y", "", w)
    groups = re.findall(r"[aeiouy]{1,2}", w)
    return max(1, len(groups))


@lru_cache(maxsize=1)
def _has_cmudict() -> bool:
    try:
        import nltk
        nltk.data.find("corpora/cmudict")
        return True
    except (ImportError, LookupError, OSError):
        return False


def flesch_reading_ease_safe(text: str, words: list[str], sentence_count: int) -> float:
    """Compute Flesch Reading Ease via textstat with an offline fallback."""
    if _has_cmudict():
        try:
            return float(textstat.flesch_reading_ease(text))
        except (LookupError, OSError, ValueError):
            pass
    if not words:
        return 0.0
    total_syllables = sum(count_syllables_fallback(w) for w in words)
    asl = len(words) / max(1, sentence_count)
    asw = total_syllables / len(words)
    return 206.835 - 1.015 * asl - 84.6 * asw


def readability_label(score: float) -> str:
    """Convert Flesch Reading Ease score to a human label."""
    if score >= 90:
        return "Very Easy"
    if score >= 80:
        return "Easy"
    if score >= 70:
        return "Fairly Easy"
    if score >= 60:
        return "Standard"
    if score >= 50:
        return "Fairly Difficult"
    if score >= 30:
        return "Difficult"
    return "Very Difficult"


def analyze_readability(text: str, is_markdown: bool = False) -> Dict[str, Any]:
    """Compute readability indices and reading-time estimates on prose content."""
    if not text or not text.strip():
        return {
            "flesch_reading_ease": 0.0,
            "readability_grade": "",
            "flesch_kincaid_grade": 0.0,
            "gunning_fog": 0.0,
            "word_count": 0,
            "raw_word_count": 0,
            "reading_time_seconds": 0,
        }

    prose = strip_markdown_for_counting(text) if is_markdown else text
    words = re.findall(r"[^\W_]+(?:['’][^\W_]+)*", prose.lower())
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", prose.strip()) if s.strip()]
    sentence_count = max(1, len(sentences))

    ease = max(0.0, min(100.0, flesch_reading_ease_safe(prose, words, sentence_count)))
    word_count = count_prose_words(text, is_markdown=is_markdown)
    raw_word_count = len(text.split())
    reading_time_seconds = max(1, math.ceil(word_count / 200 * 60)) if word_count > 0 else 0

    if _has_cmudict():
        try:
            fk_grade = round(float(textstat.flesch_kincaid_grade(prose)), 1)
            fog = round(float(textstat.gunning_fog(prose)), 1)
        except Exception:
            fk_grade = _fk_grade_fallback(words, sentence_count)
            fog = _gunning_fog_fallback(words, sentence_count)
    else:
        fk_grade = _fk_grade_fallback(words, sentence_count)
        fog = _gunning_fog_fallback(words, sentence_count)

    return {
        "flesch_reading_ease": round(ease, 1),
        "readability_grade": readability_label(ease),
        "flesch_kincaid_grade": max(0.0, fk_grade),
        "gunning_fog": max(0.0, fog),
        "word_count": word_count,
        "raw_word_count": raw_word_count,
        "reading_time_seconds": reading_time_seconds,
    }


def _fk_grade_fallback(words: list[str], sentence_count: int) -> float:
    if not words:
        return 0.0
    syllables = sum(count_syllables_fallback(w) for w in words)
    asl = len(words) / max(1, sentence_count)
    asw = syllables / len(words)
    return round(0.39 * asl + 11.8 * asw - 15.59, 1)


def _gunning_fog_fallback(words: list[str], sentence_count: int) -> float:
    if not words:
        return 0.0
    complex_words = sum(1 for w in words if count_syllables_fallback(w) >= 3)
    asl = len(words) / max(1, sentence_count)
    pct_complex = 100.0 * complex_words / len(words)
    return round(0.4 * (asl + pct_complex), 1)
