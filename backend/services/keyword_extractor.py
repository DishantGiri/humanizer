"""Keyword and technical terminology extraction service."""

from __future__ import annotations

import re
from collections import Counter
from typing import Dict, List

from services.linguistic_analyzer import FUNCTION_WORDS


def extract_keywords(text: str, protected_keywords: List[str] | None = None, top_n: int = 12) -> List[Dict[str, str | int]]:
    """Extract high-salience terms, technical terminology, and protected keywords."""
    if not text or not text.strip():
        return []

    results: List[Dict[str, str | int]] = []
    seen: set[str] = set()

    for kw in protected_keywords or []:
        clean_kw = kw.strip()
        if clean_kw and clean_kw.lower() not in seen:
            seen.add(clean_kw.lower())
            results.append({"term": clean_kw, "category": "protected", "count": len(re.findall(re.escape(clean_kw), text))})

    # Technical terms (acronyms, camelCase, hyphenated compound terms, code-like tokens)
    for m in re.finditer(r"\b(?:[A-Z]{2,}[0-9]*|[a-z]+(?:-[a-z0-9]+){1,2}|[a-z]+[A-Z][a-zA-Z0-9]+)\b", text):
        term = m.group(0)
        if len(term) >= 3 and term.lower() not in seen and term.lower() not in FUNCTION_WORDS:
            seen.add(term.lower())
            results.append({"term": term, "category": "technical", "count": 1})

    # High-frequency content terms
    tokens = [w for w in re.findall(r"\b[a-zA-Z]{4,}\b", text.lower()) if w not in FUNCTION_WORDS]
    for word, cnt in Counter(tokens).most_common(top_n * 2):
        if word not in seen and cnt >= 2:
            seen.add(word)
            results.append({"term": word, "category": "topic", "count": cnt})
        if len(results) >= top_n:
            break

    return results[:top_n]
