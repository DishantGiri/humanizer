"""Sentence and paragraph segmentation with offline NLTK/spaCy detection and lossless spans."""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from plain_language import sentences as _regex_split_sentences

logger = logging.getLogger(__name__)

_PARA_SPLIT_RE = re.compile(r"(\n[ \t]*\n(?:[ \t]*\n)*)")
_URL_ONLY_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
_CODE_LINE_RE = re.compile(r"^\s*(?:```|~~~|\|.*\|)")
_CITATION_ONLY_RE = re.compile(r"^[\s\[\(]*(?:[A-Z][a-z]+(?:\s+et\s+al\.?)?,\s*\d{4}[a-z]?|\d+)[\s\]\)\.]+$")


@lru_cache(maxsize=1)
def _detect_nltk_punkt() -> Optional[str]:
    """Return 'nltk' only if punkt_tab or punkt is already cached locally (never downloads)."""
    try:
        import nltk.data
        for resource in ("tokenizers/punkt_tab/english/", "tokenizers/punkt/english.pickle"):
            try:
                nltk.data.find(resource)
                return resource
            except LookupError:
                continue
    except Exception:
        pass
    return None


@lru_cache(maxsize=1)
def _load_spacy_sentencizer():
    """Return cached spaCy model if installed locally; never downloads."""
    try:
        import spacy
        if spacy.util.is_package("en_core_web_sm"):
            nlp = spacy.load("en_core_web_sm", disable=["ner", "lemmatizer", "tagger", "attribute_ruler"])
            if "parser" not in nlp.pipe_names and "sentencizer" not in nlp.pipe_names:
                nlp.add_pipe("sentencizer")
            return nlp
    except Exception:
        pass
    return None


def active_backend() -> str:
    """Report which segmentation backend is currently available offline."""
    if _detect_nltk_punkt():
        return "nltk"
    if _load_spacy_sentencizer() is not None:
        return "spacy"
    return "regex"


def split_sentences(text: str, backend: Optional[str] = None) -> List[str]:
    """Split a paragraph into clean sentences without mutating content."""
    if not text or not text.strip():
        return []
    cleaned = text.strip()
    choice = backend or active_backend()

    if choice == "nltk":
        try:
            from nltk.tokenize import sent_tokenize
            parts = [p.strip() for p in sent_tokenize(cleaned) if p.strip()]
            if parts:
                return parts
        except Exception as err:
            logger.debug("NLTK sent_tokenize fallback (%s).", type(err).__name__)

    if choice == "spacy":
        nlp = _load_spacy_sentencizer()
        if nlp is not None:
            try:
                doc = nlp(cleaned)
                parts = [s.text.strip() for s in doc.sents if s.text.strip()]
                if parts:
                    return parts
            except Exception as err:
                logger.debug("spaCy sentencizer fallback (%s).", type(err).__name__)

    parts = [p.strip() for p in _regex_split_sentences(cleaned) if p.strip()]
    return parts or [cleaned]


def is_eligible_sentence(sentence: str) -> bool:
    """Return True if a sentence is prose suitable for local seq2seq paraphrasing."""
    s = (sentence or "").strip()
    if len(s.split()) < 4:
        return False
    if _URL_ONLY_RE.match(s) or _CODE_LINE_RE.match(s) or _CITATION_ONLY_RE.match(s):
        return False
    # Skip sentences dominated by inline code or Markdown links/tables
    if "`" in s or "```" in s or "](" in s or s.startswith("#"):
        return False
    # Must contain alphabetic characters
    if not re.search(r"[A-Za-z]{2,}", s):
        return False
    return True


def segment_document(text: str, backend: Optional[str] = None) -> Dict[str, Any]:
    """
    Segment a document into paragraphs and sentences while preserving exact inter-paragraph
    separators so reconstruction is lossless.
    """
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    tokens = _PARA_SPLIT_RE.split(normalized)
    paragraphs: List[Dict[str, Any]] = []
    separators: List[str] = []

    for idx, chunk in enumerate(tokens):
        if idx % 2 == 1:
            separators.append(chunk)
            continue
        sents = split_sentences(chunk, backend=backend) if chunk.strip() else []
        # Preserve leading/trailing whitespace within the paragraph block
        lead = chunk[: len(chunk) - len(chunk.lstrip())] if chunk else ""
        trail = chunk[len(chunk.rstrip()) :] if chunk else ""
        # Capture exact separator between adjacent sentences inside the paragraph
        sent_entries: List[Dict[str, Any]] = []
        cursor = len(lead)
        for s_idx, sent in enumerate(sents):
            pos = chunk.find(sent, cursor)
            if pos == -1:
                sep_before = " " if s_idx > 0 else ""
            else:
                sep_before = chunk[cursor:pos] if s_idx > 0 else ""
                cursor = pos + len(sent)
            sent_entries.append({
                "index": s_idx,
                "text": sent,
                "sep_before": sep_before,
                "eligible": is_eligible_sentence(sent),
            })
        paragraphs.append({
            "index": len(paragraphs),
            "raw": chunk,
            "lead": lead,
            "trail": trail,
            "sentences": sent_entries,
        })

    return {
        "backend": backend or active_backend(),
        "paragraphs": paragraphs,
        "separators": separators,
    }
