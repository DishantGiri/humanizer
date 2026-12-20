"""Stage 1-3 Document Analyzer: full document profiling, fact/entity extraction, and structured idea mapping."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from plain_language import LITERAL, sentences as split_sentences
from rewrite_quality import protected_facts
from services.keyword_extractor import extract_keywords
from services.linguistic_analyzer import analyze_linguistics


_CITATION_RE = re.compile(
    r"\([A-Z][a-zA-Z-]+(?:\s+et\s+al\.)?,?\s*(?:19|20)\d{2}[a-z]?\)"
    r"|\[\d+(?:\s*[-,–]\s*\d+)*\]"
)


def extract_arguments_and_ideas(text: str) -> List[Dict[str, Any]]:
    """
    Stage 3: Build a structured representation of the document's paragraphs,
    main claims, and supporting details for Ultra / Advanced reconstruction.
    """
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    if not paragraphs:
        paragraphs = [p.strip() for p in text.splitlines() if p.strip()]

    structured: List[Dict[str, Any]] = []
    for idx, para in enumerate(paragraphs):
        sents = [s.strip() for s in split_sentences(para) if s.strip()]
        if not sents:
            continue
        facts = protected_facts(para)
        structured.append({
            "paragraph_index": idx,
            "lead_claim": sents[0],
            "supporting_points": sents[1:],
            "sentence_count": len(sents),
            "word_count": len(para.split()),
            "facts": facts,
        })
    return structured


def analyze_document(
    text: str,
    protected_keywords: List[str] | None = None,
    is_markdown: bool = False,
) -> Dict[str, Any]:
    """
    Stages 1-3: Perform full linguistic analysis, extract protected facts/entities/citations/terms,
    and build a structured representation of ideas.
    """
    linguistics = analyze_linguistics(text, is_markdown=is_markdown)
    facts = protected_facts(text)
    citations = _CITATION_RE.findall(text)
    literals = [m.group(0) for m in LITERAL.finditer(text) if len(m.group(0)) <= 120]
    keywords = extract_keywords(text, protected_keywords=protected_keywords)
    ideas = extract_arguments_and_ideas(text)

    return {
        "linguistics": linguistics,
        "facts": {
            **facts,
            "citations": citations[:24],
            "protected_spans": literals[:24],
        },
        "entities": linguistics["named_entities"],
        "keywords": keywords,
        "structured_ideas": ideas,
    }
