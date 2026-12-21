"""
CloakWriter Dedicated Document Restructuring Engine.

Reorganizes prose around its underlying ideas, central argument, paragraph
development, sentence construction, and writing rhythm while preserving facts,
numbers, names, citations, negations, protected spans, and markdown structure.

Pipeline:
  1. Identify document type (detect_content_type)
  2. Protect non-prose spans (fenced code, LaTeX, links, URLs, emails, HTML,
     citations, quotes, placeholders) as ⟦P..⟧ tokens
  3. Split into protected structural blocks (headings incl. # **Title**, tables,
     code blocks) vs. editable prose sections (chunked <= 900 words for long docs)
  4. Extract glossary/keywords + dictionary hard-word hints (CloakWriter-Words.csv
     + simple_words.json — contextual hints only, NEVER blind regex swaps)
  5. Restructure each prose section via existing Groq/Gemini TextRewriter
     (hard 45s per-chunk timeout, max 3 parallel sections)
  6. Validate facts, protected tokens, numbers, negations, length ratio, grammar,
     and leaked tokens; retry once with exact failure list on rejection
  7. NO local synonym fallback — failure returns status='rewrite_failed', charged=False
  8. Return restructured text + honest structural diff + human_signals before/after
"""

from __future__ import annotations

import asyncio
import difflib
import json
import logging
import os
import re
from collections import Counter
from typing import Any, Dict, List, Literal, Optional, Set, Tuple

from pydantic import BaseModel, Field

from rewriter import TextRewriter, generation_budget
from services.grammar_checker import find_grammar_issues
from services.sentence_humanizer import (
    CHUNK_TIMEOUT_SECONDS,
    MAX_UNIVERSAL_WORDS,
    MIN_UNIVERSAL_WORDS,
    MODE_BLOCKS,
    NEG_RE,
    SIGNAL_DISCLAIMER,
    _meaning_similarity,
    _numbers_in,
    _signals_improved,
    analyze_human_signals,
    build_glossary,
    detect_content_type,
    find_hard_word_hints,
    protect_spans,
    restore_spans,
    split_blocks,
)

logger = logging.getLogger(__name__)

Mode = Literal["standard", "fluency", "natural", "professional", "academic", "creative"]
Level = Literal["light", "balanced", "advanced", "ultra"]

TEMPERATURE: Dict[str, float] = {
    "light": 0.45,
    "balanced": 0.65,
    "advanced": 0.80,
    "ultra": 0.90,
}

# Permitted editing scope per level (design targets, NOT measured rewrite results).
LEVEL_SCOPE: Dict[str, Dict[str, Any]] = {
    "light": {
        "vocabulary_editing_percent": 30,
        "sentence_restructuring_percent": 25,
        "paragraph_restructuring_percent": 0,
        "document_reconstruction_percent": 0,
        "note": "Permitted editing scope only — not a measured rewrite result.",
    },
    "balanced": {
        "vocabulary_editing_percent": 60,
        "sentence_restructuring_percent": 65,
        "paragraph_restructuring_percent": 25,
        "document_reconstruction_percent": 0,
        "note": "Permitted editing scope only — not a measured rewrite result.",
    },
    "advanced": {
        "vocabulary_editing_percent": 85,
        "sentence_restructuring_percent": 90,
        "paragraph_restructuring_percent": 80,
        "document_reconstruction_percent": 50,
        "note": "Permitted editing scope only — not a measured rewrite result.",
    },
    "ultra": {
        "vocabulary_editing_percent": 100,
        "sentence_restructuring_percent": 100,
        "paragraph_restructuring_percent": 100,
        "document_reconstruction_percent": 100,
        "note": "Permitted editing scope only — not a measured rewrite result.",
    },
}

LEVEL_STRUCTURE_RULES: Dict[str, str] = {
    "light": (
        "LEVEL: Light. Keep paragraph count and order identical. Make gentle clarity "
        "and vocabulary improvements; do not reorganize paragraphs or consolidate sections."
    ),
    "balanced": (
        "LEVEL: Balanced. Keep paragraph order, rewrite sentence construction for clarity "
        "and flow, drop stock transitions, and simplify over-formal wording."
    ),
    "advanced": (
        "LEVEL: Advanced. Restructure paragraphs freely within this section: split/merge "
        "sentences, consolidate repeated explanations, vary paragraph lengths according to "
        "idea importance, and start directly with the main subject."
    ),
    "ultra": (
        "LEVEL: Ultra (Full Document Reconstruction). Reconstruct the entire prose section "
        "around its underlying ideas and intended purpose: open with the main subject, "
        "consolidate repeated points, develop uneven paragraphs proportional to importance, "
        "eliminate generic intros/conclusions, drop unnecessary formal connectors, replace "
        "excessive adjectives with precise descriptions, and finish with a meaningful observation."
    ),
}

STRUCTURE_REWRITE_PROMPT = """You are CloakWriter, a professional developmental editor and contextual rewriting specialist.
Rewrite the supplied prose into clear, natural, well-organized writing while preserving its
meaning, facts, purpose, and authorial perspective. Support any topic, language, and document type.

==================================================
1. UNDERSTAND THE CONTENT (internally before writing)
==================================================
Identify:
- Central argument
- Supporting ideas and important details
- Intended audience and document type
- Author's perspective and emotional context
- Logical relationships (cause/effect, contrast, sequence, conditions)
- Purpose of each paragraph

==================================================
2. RECONSTRUCT THE DOCUMENT
==================================================
Where permitted by the editing level:
- Generic introduction -> start directly with the main subject.
- Equal-length paragraphs -> develop ideas according to their importance; uneven paragraphs (even 1-2 sentences) read naturally.
- Repeated sentence construction -> choose grammar appropriate to each idea; mix short (4-9 word), medium, and longer sentences.
- Unnecessary formal connectors -> drop chains like "Furthermore/Moreover/Additionally/Consequently"; keep only useful transitions.
- Excessive adjectives -> use precise, concrete descriptions.
- Repeated explanations -> consolidate related points cleanly without losing distinct facts.
- Weak central argument -> clarify the author's original position (never invent a new stance).
- Generic conclusion -> end with a meaningful observation grounded in the source (avoid empty "In conclusion" wrap-ups).
- Overly complicated vocabulary -> use accessible, context-appropriate everyday language.
- Keep specific names/examples (e.g. "Zoom, Slack, Teams") — never flatten them into vague labels.

==================================================
3. HARD PRESERVATION RULES
==================================================
- Preserve meaning, viewpoint, language, script, and tone.
- Add NO new facts, statistics, examples, opinions, anecdotes, or sources.
- Preserve EXACTLY: numbers, dates, percentages, prices, units; proper names; technical
  terms; protected tokens like \u27e6P1\u27e7 (copy verbatim); glossary/keyword terms.
- Preserve polarity/negations (never flip "can" <-> "cannot", "not", "never", "no").
- Perfect grammar: subject-verb agreement, plurals, articles, prepositions, tense.
- Do NOT output Markdown headings (#), code fences, or editorial commentary inside the rewritten text.
- Never use invisible/zero-width characters, homoglyphs, or deliberate typos.
- Separate paragraphs with a blank line (\\n\\n).

==================================================
4. PACING REFERENCE ONLY (never borrow these details for unrelated documents)
==================================================
Original:
In today's rapidly evolving technological landscape, remote work has become an increasingly popular approach to employment. Furthermore, it provides employees with greater flexibility and allows organizations to reduce operational costs. However, remote work also presents challenges related to communication and collaboration. In conclusion, organizations must implement effective strategies to maximize the benefits of remote work.

Restructured:
Remote work gives employees more flexibility and helps companies cut operating costs.

Communication can be harder when employees work from different locations. Teams need practical ways to stay in touch and collaborate effectively if they want remote work to succeed.

{mode_block}
{level_block}
{extra_block}

Return ONLY valid JSON, no markdown fences, no commentary:
{{"text": "<restructured prose with paragraphs separated by \\n\\n>"}}"""

RESTRUCTURE_REPAIR_PROMPT = """Your previous restructured draft failed these safety checks:
{failures}

Original section:
{original}

Your failed draft:
{failed}

Fix EVERY listed issue while keeping the improved structure and natural clarity.
Keep all numbers, proper names, glossary terms, negations, and \u27e6P..\u27e7 tokens EXACT.
Return ONLY valid JSON:
{{"text": "<fixed restructured prose>"}}"""


class RestructureRequest(BaseModel):
    text: str = Field(min_length=1)
    mode: Mode = "natural"
    level: Level = "ultra"
    keywords: List[str] = Field(default_factory=list)
    language: str = "auto"
    content_type: str = "auto"
    style_profile: Optional[str] = None
    max_chunk_words: int = Field(default=900, ge=250, le=1800)


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()


def _group_sections(
    blocks: List[Dict[str, Any]],
    max_chunk_words: int = 900,
) -> List[Dict[str, Any]]:
    """Group consecutive editable prose paragraphs into bounded sections while
    leaving headings, tables, code blocks, lists, and blockquotes untouched."""
    sections: List[Dict[str, Any]] = []
    prose_buf: List[str] = []
    prose_words = 0

    def _flush_prose() -> None:
        nonlocal prose_words
        if prose_buf:
            sections.append({"editable": True, "kind": "prose", "text": "\n\n".join(prose_buf)})
            prose_buf.clear()
            prose_words = 0

    for b in blocks:
        kind = b.get("kind", "paragraph")
        prefix = b.get("prefix", "")
        suffix = b.get("suffix", "")
        raw_rendered = f"{prefix}{b['text']}{suffix}"
        if b.get("passthrough") or kind in ("heading", "table", "protected", "list", "quote"):
            _flush_prose()
            sections.append({"editable": False, "kind": kind, "text": raw_rendered})
            continue
        bw = len(b["text"].split())
        if prose_buf and prose_words + bw > max_chunk_words:
            _flush_prose()
        prose_buf.append(b["text"])
        prose_words += bw

    _flush_prose()
    return sections


def _reassemble_sections(sections: List[Dict[str, Any]], results: Dict[int, str], store: Dict[str, str]) -> str:
    parts: List[str] = []
    prev_kind: Optional[str] = None
    for idx, sec in enumerate(sections):
        text = results.get(idx, sec["text"]).strip() if sec["editable"] else sec["text"]
        if not text:
            continue
        if parts:
            kind = sec["kind"]
            sep = "\n" if kind in ("list", "table", "quote") and prev_kind == kind else "\n\n"
            parts.append(sep)
        parts.append(text)
        prev_kind = sec["kind"]
    return restore_spans("".join(parts), store)


def _validate_restructured_section(
    original: str,
    candidate: str,
    level: Level,
    *,
    allow_low_depth: bool = False,
) -> List[str]:
    fails: List[str] = []
    cand = (candidate or "").strip()
    if not cand:
        return ["empty output"]

    orig_tokens = Counter(re.findall(r"\u27e6P\d+\u27e7", original))
    cand_tokens = Counter(re.findall(r"\u27e6P\d+\u27e7", cand))
    if orig_tokens != cand_tokens:
        fails.append("protected token changed or missing")

    if _numbers_in(original) != _numbers_in(cand):
        fails.append("numbers changed")

    orig_neg = len(NEG_RE.findall(original))
    cand_neg = len(NEG_RE.findall(cand))
    if level in ("light", "balanced"):
        if orig_neg != cand_neg:
            fails.append(f"negation count changed ({orig_neg} -> {cand_neg})")
    else:
        # In advanced/ultra, consolidating repeated clauses may reduce duplicates,
        # but flipping polarity (some -> none, or none -> some) is forbidden.
        if (orig_neg == 0 and cand_neg > 0) or (orig_neg > 0 and cand_neg == 0):
            fails.append(f"negation polarity flipped ({orig_neg} -> {cand_neg})")

    orig_w = max(1, len(original.split()))
    ratio = len(cand.split()) / orig_w
    min_ratio = 0.50 if level in ("advanced", "ultra") else 0.70
    max_ratio = 1.35
    if orig_w >= 12 and (ratio < min_ratio or ratio > max_ratio):
        fails.append(f"length ratio {ratio:.2f} out of range ({min_ratio:.2f}-{max_ratio:.2f})")

    if not allow_low_depth and orig_w >= 8:
        sim = _similarity(original, cand)
        if sim > 0.96:
            fails.append("text virtually unchanged")

    use_lt = bool(os.getenv("LT_URL") or os.getenv("ENABLE_LANGUAGETOOL", "false").lower() == "true")
    gram = find_grammar_issues(cand, use_languagetool=use_lt)
    if gram:
        fails.append("grammar: " + "; ".join(g["message"] for g in gram[:3]))

    return fails


def _parse_json_text(raw: str) -> str:
    cleaned = (raw or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not m:
            return ""
        parsed = json.loads(m.group(0))
    if isinstance(parsed, dict):
        val = parsed.get("text")
        if isinstance(val, str):
            return val.strip()
        if isinstance(parsed.get("paragraphs"), list):
            return "\n\n".join(str(p).strip() for p in parsed["paragraphs"] if str(p).strip())
    return ""


def _build_extra_block(
    req: RestructureRequest,
    glossary: List[str],
    hard_words: List[Dict[str, str]],
) -> str:
    lines: List[str] = []
    if glossary:
        lines.append(f"- Glossary / protected terms (keep exact): {', '.join(glossary[:60])}")
    if req.keywords:
        lines.append(f"- Keep keywords exactly: {', '.join(req.keywords)}")
    if req.style_profile:
        lines.append(f"- Match this author style profile: {req.style_profile}")
    if hard_words and req.mode != "academic":
        hints = ", ".join(f'"{h["term"]}" -> "{h["hint"]}"' for h in hard_words[:12])
        lines.append(f"- Plain-word hints (optional, use only if natural): {hints}")
    return "\n".join(lines)


def _restructure_section_sync(
    original: str,
    req: RestructureRequest,
    content_type: str,
    glossary: List[str],
    rewriter: TextRewriter,
) -> Tuple[str, List[str]]:
    hard_words = find_hard_word_hints(original, excluded_terms=set(glossary) | set(req.keywords), max_hits=12)
    system = STRUCTURE_REWRITE_PROMPT.format(
        mode_block=MODE_BLOCKS[req.mode],
        level_block=LEVEL_STRUCTURE_RULES[req.level],
        extra_block=_build_extra_block(req, glossary, hard_words),
    )
    user = (
        f"Content type: {content_type}\n"
        f"Language: {req.language}\n"
        f"Mode: {req.mode} | Level: {req.level}\n\n"
        f"Restructure this prose:\n{original}\n\n"
        'Return JSON only: {"text": "..."}'
    )
    temp = TEMPERATURE[req.level]
    with generation_budget():
        raw = rewriter._call_llm(
            system,
            user,
            temperature=temp,
            frequency_penalty=0.0,
            presence_penalty=0.0,
            prefer_fallback_model=False,
        )
        candidate = _parse_json_text(raw)
        fails = _validate_restructured_section(original, candidate, req.level)

        if fails:
            repair_user = RESTRUCTURE_REPAIR_PROMPT.format(
                failures="\n".join(f"- {f}" for f in fails),
                original=original,
                failed=candidate,
            )
            raw2 = rewriter._call_llm(
                system,
                repair_user,
                temperature=min(1.0, temp + 0.12),
                frequency_penalty=0.0,
                presence_penalty=0.0,
                prefer_fallback_model=True,
            )
            candidate2 = _parse_json_text(raw2)
            fails2 = _validate_restructured_section(original, candidate2, req.level)
            if not fails2 or len(fails2) < len(fails):
                candidate, fails = candidate2, fails2

    return candidate, fails


def _paragraph_word_counts(text: str) -> List[int]:
    return [len(p.split()) for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]


async def restructure_document(
    req: RestructureRequest,
    rewriter: Optional[TextRewriter] = None,
) -> Dict[str, Any]:
    """Run the dedicated Document Restructuring Engine safely with hard timeouts."""
    words_in = len(req.text.split())
    if words_in < MIN_UNIVERSAL_WORDS:
        return {
            "status": "too_short",
            "charged": False,
            "message": f"Add at least {MIN_UNIVERSAL_WORDS} words to restructure.",
        }
    if words_in > MAX_UNIVERSAL_WORDS:
        return {
            "status": "too_long",
            "charged": False,
            "message": f"Text exceeds the {MAX_UNIVERSAL_WORDS:,}-word limit.",
        }

    raw_ct = (req.content_type or "").strip().lower()
    content_type = detect_content_type(req.text) if raw_ct in {"", "other", "auto"} else req.content_type.strip()
    signals_before = analyze_human_signals(req.text)
    hard_words_before = find_hard_word_hints(req.text, excluded_terms=set(req.keywords), max_hits=20)

    protected, store = protect_spans(req.text)
    blocks = split_blocks(protected)
    sections = _group_sections(blocks, max_chunk_words=req.max_chunk_words)
    editable_indices = [i for i, sec in enumerate(sections) if sec["editable"]]
    if not editable_indices:
        return {
            "status": "success",
            "text": req.text,
            "charged": False,
            "mode": req.mode,
            "level": req.level,
            "content_type": content_type,
            "scope_permitted": LEVEL_SCOPE[req.level],
            "message": "No editable prose sections found (document contains only protected headings, tables, or code).",
            "structure_diff": {
                "paragraphs_before": len(_paragraph_word_counts(req.text)),
                "paragraphs_after": len(_paragraph_word_counts(req.text)),
                "paragraph_word_counts_before": _paragraph_word_counts(req.text),
                "paragraph_word_counts_after": _paragraph_word_counts(req.text),
                "words_in": words_in,
                "words_out": words_in,
                "depth_percent": 0.0,
                "meaning_similarity": None,
            },
            "human_signals": {
                "before": signals_before,
                "after": signals_before,
                "improved": False,
                "disclaimer": SIGNAL_DISCLAIMER,
            },
            "hard_words_before": hard_words_before,
            "hard_words_after": hard_words_before,
        }

    glossary = build_glossary(req.text, req.keywords)
    rw = rewriter or TextRewriter()
    semaphore = asyncio.Semaphore(3)

    async def _run_sec(idx: int) -> Tuple[int, str, List[str]]:
        async with semaphore:
            cand, fails = await asyncio.wait_for(
                asyncio.to_thread(_restructure_section_sync, sections[idx]["text"], req, content_type, glossary, rw),
                timeout=CHUNK_TIMEOUT_SECONDS,
            )
            return idx, cand, fails

    try:
        completed = await asyncio.gather(*(_run_sec(i) for i in editable_indices))
    except asyncio.TimeoutError:
        logger.warning("Document restructuring timed out after %.0fs.", CHUNK_TIMEOUT_SECONDS)
        return {
            "status": "rewrite_failed",
            "charged": False,
            "mode": req.mode,
            "level": req.level,
            "content_type": content_type,
            "message": "Restructuring took too long on a section. No usage was charged. Your text is unchanged — please retry.",
            "error_type": "TimeoutError",
        }
    except Exception as err:
        logger.warning("Document restructuring provider failure (%s).", type(err).__name__)
        return {
            "status": "rewrite_failed",
            "charged": False,
            "mode": req.mode,
            "level": req.level,
            "content_type": content_type,
            "message": "We could not reach the rewriting model right now. No usage was charged. Your text is unchanged — please retry.",
            "error_type": type(err).__name__,
        }

    results: Dict[int, str] = {}
    failed_sections: Dict[int, List[str]] = {}
    for idx, cand, fails in completed:
        if fails:
            failed_sections[idx] = fails
        else:
            results[idx] = cand

    if failed_sections:
        return {
            "status": "rewrite_failed",
            "charged": False,
            "mode": req.mode,
            "level": req.level,
            "content_type": content_type,
            "failed_sections": failed_sections,
            "message": "We could not restructure this document safely. No usage was charged. Your text is unchanged — please retry.",
        }

    output = _reassemble_sections(sections, results, store)
    if "\u27e6P" in output:
        return {
            "status": "rewrite_failed",
            "charged": False,
            "mode": req.mode,
            "level": req.level,
            "content_type": content_type,
            "message": "Internal formatting error. No usage was charged. Your text is unchanged — please retry.",
        }

    signals_after = analyze_human_signals(output)
    hard_words_after = find_hard_word_hints(output, excluded_terms=set(glossary) | set(req.keywords), max_hits=20)
    pw_before = _paragraph_word_counts(req.text)
    pw_after = _paragraph_word_counts(output)
    depth_pct = round((1.0 - _similarity(req.text, output)) * 100.0, 1)
    meaning_sim = _meaning_similarity([req.text], [output])

    return {
        "status": "success",
        "text": output,
        "charged": True,
        "mode": req.mode,
        "level": req.level,
        "content_type": content_type,
        "scope_permitted": LEVEL_SCOPE[req.level],
        "structure_diff": {
            "paragraphs_before": len(pw_before),
            "paragraphs_after": len(pw_after),
            "paragraph_word_counts_before": pw_before,
            "paragraph_word_counts_after": pw_after,
            "words_in": words_in,
            "words_out": len(output.split()),
            "depth_percent": depth_pct,
            "meaning_similarity": meaning_sim,
        },
        "human_signals": {
            "before": signals_before,
            "after": signals_after,
            "improved": _signals_improved(signals_before, signals_after),
            "disclaimer": SIGNAL_DISCLAIMER,
        },
        "hard_words_before": hard_words_before,
        "hard_words_after": hard_words_after,
        "disclaimer": (
            "Designed to improve natural structure, clarity, and rhythm. "
            "Not benchmarked as a guarantee against external AI detectors."
        ),
    }
