"""Lossless paragraph, sentence, and Markdown document reconstruction."""

from __future__ import annotations

from typing import Any, Callable, Dict

from markdown_handler import humanize_markdown_document


def reconstruct_document(
    segmented: Dict[str, Any],
    replacements: Dict[str, str],
) -> str:
    """
    Reassemble a document from `segment_document()` output and a sentence replacement map,
    preserving paragraph separators, indentation, and trailing whitespace verbatim.
    """
    paragraphs = segmented.get("paragraphs", [])
    separators = segmented.get("separators", [])
    rebuilt_paras = []

    for para in paragraphs:
        sent_entries = para.get("sentences", [])
        if not sent_entries:
            rebuilt_paras.append(para.get("raw", ""))
            continue
        pieces = [para.get("lead", "")]
        for entry in sent_entries:
            if entry.get("sep_before"):
                pieces.append(entry["sep_before"])
            orig = entry["text"]
            pieces.append(replacements.get(orig, orig))
        pieces.append(para.get("trail", ""))
        rebuilt_paras.append("".join(pieces))

    out_parts = []
    for idx, para_text in enumerate(rebuilt_paras):
        out_parts.append(para_text)
        if idx < len(separators):
            out_parts.append(separators[idx])
    return "".join(out_parts)


def reconstruct_markdown(
    markdown_text: str,
    prose_rewriter: Callable[[str], str],
) -> str:
    """Rebuild a Markdown document keeping headings, tables, code fences, and links verbatim."""
    return humanize_markdown_document(markdown_text, prose_rewriter)
