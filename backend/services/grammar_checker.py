"""Grammar checking service combining deterministic rules and optional LanguageTool."""

from __future__ import annotations

import logging
import os
import re
from functools import lru_cache
from typing import Any, Dict, List, Tuple

from plain_language import sentences as split_sentences

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _get_language_tool():
    """Lazily initialize LanguageTool once per worker if explicitly enabled and local/Java available."""
    if os.getenv("ENABLE_LANGUAGETOOL", "false").lower() != "true":
        return None
    try:
        import language_tool_python
        return language_tool_python.LanguageTool("en-US")
    except Exception as err:
        logger.info("LanguageTool unavailable (%s); using built-in grammar rules.", type(err).__name__)
        return None


def find_grammar_issues(text: str, use_languagetool: bool = False) -> List[Dict[str, Any]]:
    """Conservative English grammar and boundary checks with actionable excerpts."""
    if not text or not text.strip():
        return []

    issues: List[Dict[str, Any]] = []
    seen_offsets: set[Tuple[int, str]] = set()
    sents = split_sentences(text)

    rules = [
        (
            r"\b(into|with|from|about|through|under|over|upon|at|by|to|for|of|as|how|even|between|among|than|adds|takes|sets|turns|points)\.\s+[A-Za-z]",
            "Check whether the sentence ends too early.",
        ),
        (
            r"(\b\w{2,})\.\s+([a-z])",
            "Check capitalization at the start of this sentence.",
        ),
        (
            r"\b\w{2,}\.\s+(?:Freeing|Providing|Highlighting|Leading|Making|Resulting|Creating|Allowing|Pinpointing|Offering|Helping)\b",
            "Check whether the second clause needs a subject.",
        ),
        (
            r"\b\w{2,}\.\s+(?:That|Which|Who|Whom|Whose|Where)\s+(?:expanded|was|were|had|is|are|could|would|should|resulted|showed|made)\b",
            "Check the relative clause for a missing main clause.",
        ),
        (
            r"\.{2,}|,,+|\s+[,.;:!?]|\.\s*,",
            "Review the spacing or repeated punctuation.",
        ),
        (
            r"(?i)\b(the|a|an|is|are|was|were|to|of|and|in|for|with|on)\s+\1\b",
            "Remove the repeated word if unintended.",
        ),
        (
            r"(?i)\b(?:they|we|you) (?:is|has|does)\b|\b(?:he|she|it) (?:are|have|do)\b",
            "Check subject and verb agreement.",
        ),
        (
            r"(?i)\b(?:teh|recieve|seperate|occured|definately|grammer)\b",
            "Check the spelling of this word.",
        ),
    ]

    for pattern, message in rules:
        for match in re.finditer(pattern, text):
            key = (match.start(), message)
            if key not in seen_offsets:
                seen_offsets.add(key)
                issues.append({
                    "excerpt": text[max(0, match.start() - 18) : match.end() + 18].strip(),
                    "message": message,
                    "offset": match.start(),
                })

    for sentence in sents:
        words = sentence.split()
        if len(words) <= 3 and words and words[0].lower() in (
            "that", "which", "who", "where", "because", "although", "freeing", "providing"
        ):
            offset = max(0, text.find(sentence))
            key = (offset, "Check for a sentence fragment.")
            if key not in seen_offsets:
                seen_offsets.add(key)
                issues.append({
                    "excerpt": sentence,
                    "message": "Check for a sentence fragment.",
                    "offset": offset,
                })

    if use_languagetool:
        lt = _get_language_tool()
        if lt is not None:
            try:
                for m in lt.check(text[:10000])[:25]:
                    offset = getattr(m, "offset", 0)
                    msg = getattr(m, "message", "Grammar issue")
                    key = (offset, msg)
                    if key not in seen_offsets:
                        seen_offsets.add(key)
                        issues.append({
                            "excerpt": text[max(0, offset - 12) : offset + getattr(m, "errorLength", 10) + 12].strip(),
                            "message": msg,
                            "offset": offset,
                            "replacements": list(getattr(m, "replacements", [])[:3]),
                        })
            except Exception as err:
                logger.warning("LanguageTool check skipped (%s).", type(err).__name__)

    return sorted(issues, key=lambda issue: issue["offset"])


def check_grammar(text: str, use_languagetool: bool = False) -> Dict[str, Any]:
    """Return grammar score, issue count, and top issues."""
    issues = find_grammar_issues(text, use_languagetool=use_languagetool)
    score = max(25.0, 100.0 - len(issues) * 6.0)
    return {
        "grammar_score": round(score, 1),
        "issues_count": len(issues),
        "issues": issues[:50],
    }
