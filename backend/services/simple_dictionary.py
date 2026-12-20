"""Offline simple-word dictionary loader & safe natural-language simplifier."""

from __future__ import annotations

import csv
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

_DICT_PATH = Path(__file__).resolve().parent.parent / "data" / "simple_words.json"
_CSV_PATH = Path(__file__).resolve().parent.parent / "public" / "CloakWriter-Words.csv"
_SKIP_SPAN_RE = re.compile(r"(`[^`]+`|https?://\S+|\"[^\"]*\"|\u201c[^\u201d]*\u201d|MDTOK\d+X)")


@lru_cache(maxsize=1)
def load_cloakwriter_csv() -> Dict[str, Dict[str, str]]:
    """Load all entries from backend/public/CloakWriter-Words.csv keyed by lowercase term."""
    entries: Dict[str, Dict[str, str]] = {}
    if not _CSV_PATH.exists():
        return entries
    try:
        with _CSV_PATH.open("r", encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                term = (row.get("term") or "").strip().lower()
                if not term:
                    continue
                entries[term] = {
                    "term": term,
                    "plain": (row.get("plain") or "").strip(),
                    "action": (row.get("action") or "").strip(),
                    "group": (row.get("group") or "").strip(),
                    "note": (row.get("note") or "").strip(),
                    "part_of_speech": (row.get("part_of_speech") or "").strip(),
                }
    except Exception:
        pass
    return entries


@lru_cache(maxsize=1)
def load_simple_word_dictionary() -> Dict[str, Dict[str, str]]:
    """Load the offline JSON simple-word dictionary plus safe 'Try' entries from CloakWriter-Words.csv."""
    phrases: Dict[str, str] = {}
    words: Dict[str, str] = {}

    for term, entry in load_cloakwriter_csv().items():
        if entry["action"] != "Try":
            continue
        plain = entry["plain"]
        if not plain or plain == term or "/" in plain or "(" in plain or "," in plain:
            continue
        if " " in term:
            phrases[term] = plain
        elif term.isalpha():
            words[term] = plain

    try:
        data = json.loads(_DICT_PATH.read_text(encoding="utf-8"))
        phrases.update({k.lower(): v for k, v in (data.get("phrases") or {}).items()})
        words.update({k.lower(): v for k, v in (data.get("words") or {}).items()})
    except Exception:
        pass

    return {"phrases": phrases, "words": words}


def _apply_case(original: str, replacement: str) -> str:
    if not original:
        return replacement
    if original.isupper() and len(original) > 1:
        return replacement.upper()
    if original[0].isupper():
        return replacement[0].upper() + replacement[1:]
    return replacement


def _simplify_segment(segment: str, phrases: Dict[str, str], words: Dict[str, str]) -> str:
    out = segment
    # Longer phrases first so multi-word AI clichés simplify cleanly as units
    for src in sorted(phrases.keys(), key=len, reverse=True):
        repl = phrases[src]
        pattern = r"\b" + re.escape(src) if src[-1].isalnum() else re.escape(src)
        if src[-1].isalnum():
            pattern += r"\b"

        def _repl(m: re.Match, r: str = repl) -> str:
            return _apply_case(m.group(0), r)

        out = re.sub(pattern, _repl, out, flags=re.IGNORECASE)

    # Single words — never touch ALL-CAPS acronyms or capitalized proper nouns
    def _word_sub(m: re.Match) -> str:
        tok = m.group(0)
        if tok.isupper() and len(tok) > 1:
            return tok
        key = tok.lower()
        repl = words.get(key)
        if not repl and len(tok) >= 8 and tok.islower():
            # Optional WordNet + wordfreq lookup for unmapped complex words
            try:
                from services.dictionary_service import get_contextual_simple_synonym
                cand = get_contextual_simple_synonym(key, min_zipf=4.6)
                if cand and len(cand) < len(tok):
                    repl = cand
            except Exception:
                pass
        if not repl:
            return tok
        return _apply_case(tok, repl)

    return re.sub(r"\b[A-Za-z']+\b", _word_sub, out)


def normalize_typography(text: str) -> str:
    """Replace curly quotes/apostrophes and non-breaking spaces/hyphens with clean ASCII."""
    return (
        text.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2011", "-")
        .replace("\u00a0", " ")
    )


def apply_simple_words(text: str) -> str:
    """
    Replace formal / AI-stock wording with plain everyday words from the offline
    dictionary while preserving code spans, URLs, direct quotes, and MDTOK tokens.
    """
    if not text or not text.strip():
        return text
    dct = load_simple_word_dictionary()
    phrases, words = dct["phrases"], dct["words"]
    if not phrases and not words:
        return normalize_typography(text)

    parts = _SKIP_SPAN_RE.split(text)
    for i in range(0, len(parts), 2):
        parts[i] = _simplify_segment(normalize_typography(parts[i]), phrases, words)
    return "".join(parts)
