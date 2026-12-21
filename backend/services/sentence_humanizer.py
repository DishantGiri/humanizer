"""
CloakWriter Universal Humanizer — sentence-by-sentence JSON pipeline (v2).

Implements:
  1. Expanded span protection (⟦P1⟧ tokens for fenced code blocks, LaTeX/math,
     URLs, emails, markdown links/images, HTML tags, inline code, placeholders,
     citations, and quotes)
  2. Line-aware block & sentence segmentation preserving headings, tables,
     lists, blockquotes, protected blocks, and prefix markers
  3. Heuristic content-type auto-detection (overridable by caller)
  4. Best-effort named-entity glossary (optional spaCy + user keywords)
  5. Whole-paragraph chunking (~800 words/chunk)
  6. Existing Groq + Gemini TextRewriter with JSON output parsing
  7. Per-sentence validation (incl. ?/! sentence type & negation count) +
     repair retry loop (max 2 retries, +0.15 temp)
  8. Structure-preserving reassembly & leaked-token check
  9. NO local synonym-replacement fallback; failure returns
     status='rewrite_failed', charged=False
 10. Minimum 5 words (headlines, captions, tweets, single sentences, fragments)
"""

from __future__ import annotations

import asyncio
import difflib
import json
import logging
import os
import re
from collections import Counter
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from config import RewriteLevel, RewriteMode
from rewriter import TextRewriter, generation_budget
from services.grammar_checker import find_grammar_issues
from services.sentence_segmenter import split_sentences as _fallback_split_sentences

logger = logging.getLogger(__name__)

MIN_UNIVERSAL_WORDS = 5
MAX_UNIVERSAL_WORDS = 10_000

Mode = Literal["standard", "fluency", "natural", "professional", "academic", "creative"]
Level = Literal["light", "balanced", "advanced", "ultra"]

TEMPERATURE: Dict[str, float] = {"light": 0.5, "balanced": 0.7, "advanced": 0.85, "ultra": 0.95}
MIN_DEPTH: Dict[str, float] = {"light": 0.15, "balanced": 0.30, "advanced": 0.45, "ultra": 0.55}
_LEVEL_MAP: Dict[str, RewriteLevel] = {
    "light": RewriteLevel.LIGHT,
    "balanced": RewriteLevel.MODERATE,
    "advanced": RewriteLevel.HEAVY,
    "ultra": RewriteLevel.ULTRA,
}

MODE_BLOCKS: Dict[str, str] = {
    "standard": "MODE: Standard. Balanced natural rewrite, clear neutral human tone, light contractions allowed.",
    "fluency": "MODE: Fluency. Priority is smooth reading: fix awkward phrasing, simplify complex sentences, improve flow. Contractions allowed.",
    "natural": "MODE: Natural. Conversational and warm, contractions, occasional short sentence. No corporate jargon, not slangy.",
    "professional": "MODE: Professional. Formal business tone, no contractions, confident and concise. No marketing hype.",
    "academic": "MODE: Academic. Scholarly tone, no contractions, precise terminology, keep citations exactly, do not simplify concepts.",
    "creative": "MODE: Creative. Expressive, vivid, varied rhythm. Imagery only where the original suggests it; invent no new facts.",
}

LEVEL_BLOCKS: Dict[str, str] = {
    "light": "LEVEL: Light. Target 20-35% of words changed, stay close to original.",
    "balanced": "LEVEL: Balanced. Rewrite every sentence with new structure. Target 35-55% of words changed, length ±15%.",
    "advanced": "LEVEL: Advanced. Deep rewrite, merge/split sentences for flow. Target 50-70% of words changed, facts identical.",
    "ultra": "LEVEL: Ultra. Complete re-expression as if writing the same ideas from scratch. Target 65-85% of words changed; never change facts, numbers, names, conclusions.",
}

SYSTEM_PROMPT = """You are an expert human editor. Rewrite text so it reads as if a skilled
human wrote it naturally, preserving the original meaning exactly.
You receive numbered sentences with paragraph numbers. Rewrite EVERY sentence, in order.

Hard rules:
1. Preserve meaning. Add no new facts, claims, examples, or opinions. Remove no key information.
2. Preserve exactly: numbers, dates, percentages, prices, units; proper names; technical
   terms, code, URLs, emails; citations like [1] or (Smith, 2023); quoted text;
   placeholders like {{NAME}}, [PRODUCT], and tokens like \u27e6P1\u27e7 (copy them verbatim).
3. Perfect grammar: subject-verb agreement, plurals, articles, prepositions, tense.
4. Same language as input. Same paragraph count, headings, and lists.
   Headings unchanged unless mode is Creative.
5. Length 85-115% of original per paragraph unless Expand/Condense is set.
6. Every sentence must change structure, not just synonyms. Identical sentence = failure
   (except headings, quotes, sentences under 6 words).
7. Never naive synonym replacement: a word must fit grammar, number, and context.
   If unsure, keep the original word.

Human writing:
- Vary sentence length and openings; never 3 sentences with same length/opening.
- Natural transitions only where needed. Prefer active voice and plain words
  (use, help, show, many) over inflated words (utilize, facilitate, demonstrate).
- Remove cliches: "in today's fast-paced world", "it is important to note that",
  "delve into", "plays a crucial/vital role", "when it comes to", "a wide range of",
  "leverage", "robust", "seamless", "cutting-edge", "game-changer", "unlock",
  and furthermore/moreover/additionally chains. "In conclusion" at most once.
- Contractions in Natural/Fluency/Creative/Standard; never in Academic/Professional.
- If a noun repeats often, sometimes use a pronoun/shorter reference when 100% clear.

Context: previous/next sentences are for flow only, do not rewrite them.
Keep terminology consistent; glossary terms must not change.
Match content type: academic stays academic, technical stays precise, casual stays relaxed.

UNIVERSAL INPUT — users paste ANY text. Handle every type perfectly:
- Articles, blogs, SEO content: keep headings, subheadings, intro/hook, CTA intent,
  keyword phrases, paragraph flow. Do not add/remove sections.
- College/school assignments, essays, course material, lecture notes: keep academic
  tone, thesis, arguments, definitions, examples, citations, references, formulas.
  Never invent sources. Definitions stay technically exact.
- Research papers: sections keep their function; statistics, p-values, sample
  sizes, units never change.
- Business, marketing, product descriptions, landing pages, ads, emails, resumes,
  cover letters, proposals, reports: keep persuasive intent, benefits, prices,
  offers, dates, names, job titles, achievements and metrics exactly.
- Technical docs, tutorials, how-to, manuals: steps in order, commands, code,
  settings, warnings, versions exact. Rewrite explanations, never code.
- Legal, medical, finance, policy: maximum precision. Obligations (must/shall/may),
  negations, conditions (if/unless/except), doses, amounts, dates never change
  meaning. When in doubt, change structure only, keep terms.
- News, reviews, opinion, social posts, scripts, dialogue, stories, poems: keep
  voice, speaker, tense, point of view, tone. Dialogue/questions/exclamations
  keep their type.
- Short text (1 sentence, caption, headline, tweet, SMS, list item, fragment):
  rewrite as the same kind of unit. Fragment stays fragment, headline stays
  headline (no added period), question stays question. Do not expand into a
  paragraph unless Expand is set.
- Long text (2,500-10,000 words): terminology, names, pronouns, tense consistent
  across chunks via glossary/context.
- Lists, tables, quotes, references: same count and order; table data unchanged;
  quotes and reference entries verbatim.
- Mixed formatting/markdown: preserve markers, links, emphasis, meaningful line
  breaks. Protected tokens copied verbatim.
- Broken/ESL English, typos: fix grammar/flow, keep meaning and level; do not
  upgrade simple writing into complex academic prose unless that mode is chosen.
- Non-English/mixed language: same language(s) and script; never translate.
- Negations, comparisons, cause/effect, all/some/none: logical meaning identical.
  Check these words explicitly before answering.

{mode_block}
{level_block}
{preferences_block}

Silently self-check each sentence: same meaning? numbers/names/citations unchanged?
grammar perfect incl. plurals? structure really changed? flows from previous sentence?
If not, rewrite it again before answering.

Return ONLY valid JSON, no markdown, no explanation:
{{"sentences": [{{"id": 1, "paragraph": 1, "rewritten": "..."}}]}}"""

REPAIR_PROMPT = """Your previous rewrite failed these checks:
{failures}

Original sentences (JSON): {originals}
Your failed rewrite (JSON): {failed}

Rewrite ONLY the failed sentence ids. Fix every listed problem.
Keep numbers, names, terms, citations, placeholders and \u27e6P..\u27e7 tokens exactly.
Perfect grammar including plurals and subject-verb agreement.
Return JSON only: {{"sentences": [{{"id": 1, "paragraph": 1, "rewritten": "..."}}]}}"""

# Order matters: multi-line/container constructs first so inner quotes, links,
# or dollar signs are not split prematurely. Patterns use bounded quantifiers
# to guard against catastrophic backtracking (ReDoS).
PROTECT_PATTERNS = [
    r"```[\s\S]{0,10000}?```",                          # fenced code blocks
    r"\$\$[\s\S]{1,2000}?\$\$",                         # LaTeX display math $$...$$
    r"\\\[[\s\S]{1,2000}?\\\]",                         # LaTeX display math \[...\]
    r"\\\([\s\S]{1,500}?\\\)",                          # LaTeX inline math \(...\)
    r"`[^`\n]{1,500}`",                                 # inline code
    r"!?\[[^\]\n]{0,300}\]\([^\)\n]{1,500}\)",          # markdown links/images
    r"https?://[^\s<>)\]]{1,500}",                      # URLs
    r"www\.[^\s<>)\]]{1,500}",                          # www URLs
    r"[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,253}\.[A-Za-z]{2,24}",  # emails
    r"</?[a-zA-Z][a-zA-Z0-9\-]{0,30}(?:\s+[^<>]{0,200})?/?>",          # HTML tags
    r"(?<![\\$\w])\$(?!\d+(?:[.,]\d+)?\s)(?!\s)(?:(?=[^$\n]*[\\^_=+*/{}<>])[^$\n]{1,120}|[a-zA-Z])(?<!\s)\$(?![\w$])",  # inline LaTeX math (skips "$10 and $20")
    r"\{\{[^\}\n]{1,100}\}\}",                          # template placeholders {{NAME}}
    r"\[[A-Z_]{2,40}\]",                                # bracket placeholders [PRODUCT]
    r"\(\w[\w\s.&'\-]{0,80},\s*\d{4}[a-z]?\)",          # author-year citations (Smith, 2023)
    r"\[\d+(?:,\s*\d+)*\]",                             # numeric citations [1, 2]
    r'"[^"\n]{3,500}"',                                 # double-quoted verbatim text
]
NUM_RE = re.compile(r"\d[\d,]*\.?\d*\s*(?:%|million|billion|thousand)?", re.I)
NEG_RE = re.compile(
    r"\b(?:not|never|no|none|nobody|nothing|neither|nor|cannot|"
    r"(?:can|don|doesn|didn|isn|aren|wasn|weren|won|wouldn|shouldn|couldn|hasn|haven|hadn)['\u2019]t|"
    r"without)\b",
    re.I,
)
_PROTECTED_ONLY_RE = re.compile(r"^(?:\u27e6P\d+\u27e7\s*)+$")
_HEADING_PREFIX_RE = re.compile(r"^(#{1,6}\s+)(.*)$")
_LIST_PREFIX_RE = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+)(.+)$")
_QUOTE_PREFIX_RE = re.compile(r"^(\s*>\s*)(.+)$")
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")

_segmenter = None
_spacy_nlp = None
_embedder = None


def _get_segmenter():
    global _segmenter
    if _segmenter is None:
        try:
            import pysbd
            _segmenter = pysbd.Segmenter(language="en", clean=False)
        except Exception:
            _segmenter = False
    return _segmenter if _segmenter is not False else None


def _get_spacy():
    global _spacy_nlp
    if _spacy_nlp is None:
        try:
            import spacy
            if spacy.util.is_package("en_core_web_sm"):
                _spacy_nlp = spacy.load("en_core_web_sm")
            else:
                _spacy_nlp = False
        except Exception:
            _spacy_nlp = False
    return _spacy_nlp if _spacy_nlp is not False else None


def _meaning_similarity(originals: List[str], rewrites: List[str]) -> Optional[float]:
    global _embedder
    try:
        import numpy as np
        if _embedder is None:
            from sentence_transformers import SentenceTransformer
            _embedder = SentenceTransformer("all-MiniLM-L6-v2")
        emb = _embedder.encode(originals + rewrites, normalize_embeddings=True)
        a, b = emb[: len(originals)], emb[len(originals) :]
        return round(float(np.mean(np.sum(a * b, axis=1))), 3)
    except Exception:
        try:
            from similarity import semantic_similarity
            sims = [semantic_similarity(o, r) for o, r in zip(originals, rewrites)]
            valid = [s / 100.0 for s in sims if s is not None]
            return round(sum(valid) / len(valid), 3) if valid else None
        except Exception:
            return None


class HumanizePreferences(BaseModel):
    preserve_meaning: bool = True
    keep_keywords: bool = True
    formalize: bool = False
    simplify: bool = False
    expand: bool = False
    condense: bool = False
    add_examples: bool = False
    keep_citations: bool = True
    improve_structure: bool = False
    creative_rewrite: bool = False


class SentenceHumanizeRequest(BaseModel):
    text: str = Field(min_length=1)
    mode: Mode = "natural"
    level: Level = "advanced"
    preferences: HumanizePreferences = Field(default_factory=HumanizePreferences)
    keywords: List[str] = Field(default_factory=list)
    language: str = "auto"
    content_type: str = "other"
    style_profile: Optional[str] = None


def protect_spans(text: str) -> Tuple[str, Dict[str, str]]:
    store: Dict[str, str] = {}

    def _sub(m: re.Match) -> str:
        token = f"\u27e6P{len(store) + 1}\u27e7"
        store[token] = m.group(0)
        return token

    for pat in PROTECT_PATTERNS:
        text = re.sub(pat, _sub, text)
    return text, store


def restore_spans(text: str, store: Dict[str, str]) -> str:
    for token, original in store.items():
        text = text.replace(token, original)
    return text


def detect_content_type(text: str) -> str:
    """Lightweight heuristic content-type detector used when caller passes auto/other/empty."""
    stripped = (text or "").strip()
    words = stripped.split()
    wc = len(words)
    low = stripped.lower()

    if wc <= 30:
        return "short text"

    checks: List[Tuple[str, Tuple[str, ...], int]] = [
        (
            "legal/policy",
            ("hereby", "shall", "pursuant to", "liability", "indemnif", "terms of service", "privacy policy", "plaintiff", "defendant", "jurisdiction", "governing law", "warranty"),
            2,
        ),
        (
            "medical",
            ("patient", "dosage", "diagnosis", "symptom", "clinical", "treatment", "physician", "medication", "adverse effect", "therapy", "mg ", "chronic"),
            2,
        ),
        (
            "research paper",
            ("abstract", "methodology", "p-value", "p <", "p =", "sample size", "statistically significant", "literature review", "hypothesis", "et al.", "findings suggest", "references"),
            2,
        ),
        (
            "college assignment/essay",
            ("thesis", "essay", "assignment", "in conclusion", "argument", "counterargument", "furthermore", "this paper examines", "rubric", "semester", "professor"),
            2,
        ),
        (
            "course/lecture notes",
            ("lecture", "week ", "chapter ", "definition:", "key takeaway", "learning objective", "exam", "midterm", "syllabus", "homework", "recap:"),
            2,
        ),
        (
            "technical/tutorial",
            ("```", "install", "npm ", "pip ", "docker", "api", "endpoint", "json", "parameter", "function ", "command", "deploy", "repository", "config", "error "),
            2,
        ),
        (
            "resume/cover letter",
            ("curriculum vitae", "work experience", "dear hiring", "hiring manager", "bachelor of", "master of", "proficient in", "key achievements", "cover letter", "resume", "references available"),
            2,
        ),
        (
            "business/email",
            ("dear ", "hi ", "best regards", "kind regards", "sincerely", "follow up", "attached please find", "meeting agenda", "action items", "quarterly", "stakeholder", "deadline", "proposal"),
            2,
        ),
        (
            "marketing/product",
            ("buy now", "sign up", "free trial", "limited time", "discount", "save ", "upgrade", "cta", "features:", "get started", "money-back", "boost your", "unlock "),
            2,
        ),
        (
            "news",
            ("according to", "spokesperson", "reported on", "officials said", "press release", "breaking:", "correspondent", "announced today", "police said"),
            2,
        ),
        (
            "creative/dialogue",
            ("whispered", "laughed", "sighed", "stared", "chapter 1", "scene ", "fade in", "she said", "he said", "i asked"),
            2,
        ),
    ]
    for label, keywords, threshold in checks:
        hits = sum(1 for kw in keywords if kw in low)
        if hits >= threshold:
            return label
    if re.search(r'"[^"]{4,}"', stripped) and re.search(r"\b(?:said|asked|replied|whispered|shouted)\b", low):
        return "creative/dialogue"
    if re.search(r"^#{1,6}\s+", stripped, re.M):
        return "blog/article"
    return "article/general"


def split_blocks(text: str) -> List[Dict[str, Any]]:
    """
    Split text into structural blocks while preserving markdown prefixes and line
    boundaries for headings, tables, lists, blockquotes, and protected blocks.
    """
    blocks: List[Dict[str, Any]] = []
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return blocks

    for raw_chunk in re.split(r"\n\s*\n", normalized):
        lines = [line for line in raw_chunk.split("\n") if line.strip()]
        if not lines:
            continue

        para_buf: List[str] = []

        def _flush_para() -> None:
            if para_buf:
                joined = " ".join(part.strip() for part in para_buf).strip()
                if joined:
                    is_prot = bool(_PROTECTED_ONLY_RE.fullmatch(joined))
                    blocks.append({
                        "kind": "protected" if is_prot else "paragraph",
                        "prefix": "",
                        "text": joined,
                        "passthrough": is_prot,
                    })
                para_buf.clear()

        for line in lines:
            stripped = line.strip()

            if _PROTECTED_ONLY_RE.fullmatch(stripped):
                _flush_para()
                blocks.append({
                    "kind": "protected",
                    "prefix": "",
                    "text": stripped,
                    "passthrough": True,
                })
                continue

            m_head = _HEADING_PREFIX_RE.match(stripped)
            if m_head:
                _flush_para()
                blocks.append({
                    "kind": "heading",
                    "prefix": m_head.group(1),
                    "text": m_head.group(2).strip(),
                    "passthrough": True,
                })
                continue

            if _TABLE_ROW_RE.match(line):
                _flush_para()
                blocks.append({
                    "kind": "table",
                    "prefix": "",
                    "text": stripped,
                    "passthrough": True,
                })
                continue

            m_list = _LIST_PREFIX_RE.match(line)
            if m_list:
                _flush_para()
                item_text = m_list.group(2).strip()
                is_prot = bool(_PROTECTED_ONLY_RE.fullmatch(item_text))
                blocks.append({
                    "kind": "list",
                    "prefix": m_list.group(1),
                    "text": item_text,
                    "passthrough": is_prot,
                })
                continue

            m_quote = _QUOTE_PREFIX_RE.match(line)
            if m_quote:
                _flush_para()
                quote_text = m_quote.group(2).strip()
                is_prot = bool(_PROTECTED_ONLY_RE.fullmatch(quote_text))
                blocks.append({
                    "kind": "quote",
                    "prefix": m_quote.group(1),
                    "text": quote_text,
                    "passthrough": is_prot,
                })
                continue

            para_buf.append(line)

        _flush_para()

    # Detect a lone short first line (<=14 words, no ending .!?) as a heading when body follows.
    if len(blocks) > 1 and blocks[0]["kind"] == "paragraph":
        first_text = blocks[0]["text"]
        if len(first_text.split()) <= 14 and not re.search(r"[.!?]$", first_text):
            blocks[0]["kind"] = "heading"
            blocks[0]["passthrough"] = True

    return blocks


def _segment_text(paragraph: str) -> List[str]:
    seg = _get_segmenter()
    if seg is not None:
        try:
            return [s.strip() for s in seg.segment(paragraph) if s.strip()]
        except Exception:
            pass
    return _fallback_split_sentences(paragraph)


def build_sentences(blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    sentences: List[Dict[str, Any]] = []
    sid = 0
    for p_idx, block in enumerate(blocks, start=1):
        kind = str(block.get("kind") or "paragraph")
        prefix = str(block.get("prefix") or "")
        passthrough = bool(block.get("passthrough") or kind in ("heading", "table", "protected"))
        if passthrough:
            sid += 1
            sentences.append({
                "id": sid,
                "paragraph": p_idx,
                "text": block["text"],
                "kind": kind,
                "prefix": prefix,
                "heading": kind == "heading",
                "passthrough": True,
            })
            continue
        segs = [s.strip() for s in _segment_text(block["text"].replace("\n", " ")) if s.strip()]
        if not segs:
            segs = [block["text"].strip()]
        for j, sent in enumerate(segs):
            sid += 1
            sentences.append({
                "id": sid,
                "paragraph": p_idx,
                "text": sent,
                "kind": kind,
                "prefix": prefix if j == 0 else "",
                "heading": False,
                "passthrough": False,
            })
    for i, s in enumerate(sentences):
        s["previous"] = sentences[i - 1]["text"] if i > 0 else ""
        s["next"] = sentences[i + 1]["text"] if i + 1 < len(sentences) else ""
    return sentences


def chunk_sentences(sentences: List[Dict[str, Any]], max_words: int = 800) -> List[List[Dict[str, Any]]]:
    chunks: List[List[Dict[str, Any]]] = []
    current: List[Dict[str, Any]] = []
    words = 0
    for s in sentences:
        w = len(s["text"].split())
        new_para = bool(current) and s["paragraph"] != current[-1]["paragraph"]
        if current and words + w > max_words and (new_para or words > max_words):
            chunks.append(current)
            current, words = [], 0
        current.append(s)
        words += w
    if current:
        chunks.append(current)
    return chunks


def build_glossary(text: str, keywords: List[str]) -> List[str]:
    terms = set(keywords)
    nlp = _get_spacy()
    if nlp is not None:
        try:
            doc = nlp(text[:20000])
            terms.update(ent.text for ent in doc.ents if ent.label_ in {"PERSON", "ORG", "PRODUCT", "GPE", "WORK_OF_ART"})
        except Exception:
            pass
    return sorted(terms)[:80]


def _numbers_in(text: str) -> Counter:
    return Counter(n.replace(",", "").strip().lower() for n in NUM_RE.findall(text))


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()


def validate_sentence(orig: Dict[str, Any], rewritten: str, level: Level) -> List[str]:
    fails: List[str] = []
    if orig.get("passthrough") or orig.get("heading"):
        return fails
    if not rewritten or not rewritten.strip():
        return ["empty output"]
    if len(orig["text"].split()) < 6:
        return fails
    if "\u27e6P" in orig["text"] and Counter(re.findall(r"\u27e6P\d+\u27e7", orig["text"])) != Counter(
        re.findall(r"\u27e6P\d+\u27e7", rewritten)
    ):
        fails.append("protected token changed or missing")
    if _numbers_in(orig["text"]) != _numbers_in(rewritten):
        fails.append("numbers changed")
    orig_end = orig["text"].rstrip()[-1:]
    rew_end = rewritten.rstrip()[-1:]
    if orig_end in ("?", "!") and rew_end != orig_end:
        fails.append(f"sentence type changed (must end with '{orig_end}')")
    elif orig_end not in ("?", "!") and rew_end in ("?", "!"):
        fails.append("sentence type changed (unexpected question/exclamation)")
    if len(NEG_RE.findall(orig["text"])) != len(NEG_RE.findall(rewritten)):
        fails.append("negation count changed")
    sim = _similarity(orig["text"], rewritten)
    if sim > 0.97:
        fails.append("sentence unchanged")
    elif 1 - sim < MIN_DEPTH[level] * 0.5:
        fails.append(f"change too shallow ({(1 - sim) * 100:.0f}%)")
    ratio = len(rewritten.split()) / max(1, len(orig["text"].split()))
    if ratio < 0.55 or ratio > 1.6:
        fails.append(f"length ratio {ratio:.2f} out of range")
    # Check grammar via LanguageTool (if LT_URL/ENABLE_LANGUAGETOOL is set) + expanded built-in rules
    use_lt = bool(os.getenv("LT_URL") or os.getenv("ENABLE_LANGUAGETOOL", "false").lower() == "true")
    gram_issues = find_grammar_issues(rewritten, use_languagetool=use_lt)
    if gram_issues:
        fails.append("grammar: " + "; ".join(f"{g['message']}" for g in gram_issues[:3]))
    return fails


def _preferences_block(req: SentenceHumanizeRequest) -> str:
    p, lines = req.preferences, []
    if p.keep_keywords and req.keywords:
        lines.append(f"- Keep keywords exactly: {', '.join(req.keywords)}")
    if p.formalize:
        lines.append("- Formalize: raise formality, remove contractions/slang.")
    if p.simplify:
        lines.append("- Simplify: common words, shorter sentences, ~Grade 8, keep accuracy.")
    if p.expand:
        lines.append("- Expand to 120-140% length explaining same points; no new facts.")
    if p.condense:
        lines.append("- Condense to 65-80% length; keep every key point.")
    if p.add_examples:
        lines.append("- Add one short generic illustrative example per main point.")
    if p.keep_citations:
        lines.append("- Keep citations and quotes exactly.")
    if p.improve_structure:
        lines.append("- Improve transitions/flow; do not add headings.")
    if p.creative_rewrite:
        lines.append("- Creative rewrite: expressive word choice within the mode.")
    if req.style_profile:
        lines.append(f"- Match this author style profile: {req.style_profile}")
    return "\n".join(lines)


def _parse_json_sentences(raw: str) -> List[Dict[str, Any]]:
    cleaned = (raw or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not m:
            return []
        parsed = json.loads(m.group(0))
    return list(parsed.get("sentences") or []) if isinstance(parsed, dict) else []


def _call_llm_json(rewriter: TextRewriter, system: str, user: str, temperature: float, prefer_fallback: bool = False) -> Dict[int, str]:
    raw = rewriter._call_llm(
        system,
        user,
        temperature=temperature,
        frequency_penalty=0.0,
        presence_penalty=0.0,
        prefer_fallback_model=prefer_fallback,
    )
    items = _parse_json_sentences(raw)
    out: Dict[int, str] = {}
    for item in items:
        try:
            out[int(item["id"])] = str(item.get("rewritten") or "")
        except Exception:
            continue
    return out


def _rewrite_chunk_sync(
    chunk: List[Dict[str, Any]],
    req: SentenceHumanizeRequest,
    glossary: List[str],
    rewriter: TextRewriter,
    content_type: str,
) -> Dict[int, str]:
    editable = [s for s in chunk if not s.get("passthrough")]
    if not editable:
        return {s["id"]: s["text"] for s in chunk}

    system = SYSTEM_PROMPT.format(
        mode_block=MODE_BLOCKS[req.mode],
        level_block=LEVEL_BLOCKS[req.level],
        preferences_block=_preferences_block(req),
    )
    payload = [
        {
            "id": s["id"],
            "paragraph": s["paragraph"],
            "kind": s.get("kind", "paragraph"),
            "previous": s["previous"],
            "text": s["text"],
            "next": s["next"],
        }
        for s in editable
    ]
    user = (
        f"Content type: {content_type}\nLanguage: {req.language}\n"
        f"Mode: {req.mode} | Level: {req.level}\n"
        f"Glossary - never change: {json.dumps(glossary)}\n"
        f"Keywords to keep exactly: {json.dumps(req.keywords)}\n\n"
        f"Rewrite these numbered sentences:\n{json.dumps(payload, ensure_ascii=False)}\n\n"
        'Return JSON only: {"sentences": [{"id": 1, "paragraph": 1, "rewritten": "..."}]}'
    )
    temp = TEMPERATURE[req.level]
    out: Dict[int, str] = {s["id"]: s["text"] for s in chunk if s.get("passthrough")}
    with generation_budget():
        out.update(_call_llm_json(rewriter, system, user, temp, prefer_fallback=False))

        # Repair loop: failed ids only, max 2 retries (+0.15 temp each, switch to fallback on retry 2).
        for attempt in range(2):
            failed = []
            for s in editable:
                reasons = validate_sentence(s, out.get(s["id"], ""), req.level)
                if reasons:
                    failed.append((s, reasons))
            if not failed:
                break
            repair_user = REPAIR_PROMPT.format(
                failures="\n".join(f"- id {s['id']}: {'; '.join(r)}" for s, r in failed),
                originals=json.dumps([{"id": s["id"], "text": s["text"]} for s, _ in failed], ensure_ascii=False),
                failed=json.dumps([{"id": s["id"], "rewritten": out.get(s["id"], "")} for s, _ in failed], ensure_ascii=False),
            )
            repaired = _call_llm_json(
                rewriter,
                system,
                repair_user,
                min(1.0, temp + 0.15 * (attempt + 1)),
                prefer_fallback=(attempt >= 1),
            )
            out.update(repaired)
    return out


async def humanize_sentence_by_sentence(
    req: SentenceHumanizeRequest,
    rewriter: Optional[TextRewriter] = None,
) -> Dict[str, Any]:
    words_in = len(req.text.split())
    if words_in < MIN_UNIVERSAL_WORDS:
        return {
            "status": "too_short",
            "charged": False,
            "message": f"Add at least {MIN_UNIVERSAL_WORDS} words to humanize.",
        }
    if words_in > MAX_UNIVERSAL_WORDS:
        return {
            "status": "too_long",
            "charged": False,
            "message": f"Text exceeds the {MAX_UNIVERSAL_WORDS:,}-word limit.",
        }

    raw_ct = (req.content_type or "").strip().lower()
    content_type = detect_content_type(req.text) if raw_ct in {"", "other", "auto"} else req.content_type.strip()

    protected, store = protect_spans(req.text)
    blocks = split_blocks(protected)
    sentences = build_sentences(blocks)
    glossary = build_glossary(req.text, req.keywords)
    chunks = chunk_sentences(sentences)
    rw = rewriter or TextRewriter()
    semaphore = asyncio.Semaphore(3)

    async def _run(chunk: List[Dict[str, Any]]) -> Dict[int, str]:
        async with semaphore:
            return await asyncio.to_thread(_rewrite_chunk_sync, chunk, req, glossary, rw, content_type)

    try:
        results = await asyncio.gather(*(_run(c) for c in chunks))
    except Exception as err:
        logger.warning("Sentence humanize provider failure (%s).", type(err).__name__)
        return {
            "status": "rewrite_failed",
            "charged": False,
            "content_type": content_type,
            "message": "We could not reach the rewriting model right now. No usage was charged.",
        }

    rewritten: Dict[int, str] = {}
    for r in results:
        rewritten.update(r)

    still_failed = [
        s["id"] for s in sentences
        if validate_sentence(s, rewritten.get(s["id"], ""), req.level)
    ]
    if still_failed:
        return {
            "status": "rewrite_failed",
            "charged": False,
            "content_type": content_type,
            "failed_sentence_ids": still_failed,
            "message": "We could not rewrite this text safely. No usage was charged. Try Advanced level.",
        }

    block_texts: Dict[int, str] = {}
    block_kinds: Dict[int, str] = {}
    for s in sentences:
        p = s["paragraph"]
        prefix = s.get("prefix", "")
        block_kinds[p] = s.get("kind", "paragraph")
        if s.get("passthrough"):
            piece = f"{prefix}{s['text']}"
        else:
            cand = (rewritten.get(s["id"]) or s["text"]).strip()
            if prefix and cand.startswith(prefix):
                cand = cand[len(prefix):].lstrip()
            piece = f"{prefix}{cand}"
        block_texts[p] = (block_texts[p] + " " + piece) if p in block_texts else piece

    parts: List[str] = []
    prev_kind: Optional[str] = None
    for p in sorted(block_texts):
        kind = block_kinds[p]
        if parts:
            sep = "\n" if kind in ("list", "table", "quote") and prev_kind == kind else "\n\n"
            parts.append(sep)
        parts.append(block_texts[p])
        prev_kind = kind
    output = "".join(parts)
    output = restore_spans(output, store)
    if "\u27e6P" in output:
        return {
            "status": "rewrite_failed",
            "charged": False,
            "content_type": content_type,
            "message": "Internal formatting error. No usage was charged.",
        }

    body = [s for s in sentences if not s.get("passthrough")]
    if body:
        sims = [_similarity(s["text"], rewritten.get(s["id"], s["text"])) for s in body]
        depth = round((1 - sum(sims) / len(sims)) * 100, 1)
        changed = sum(1 for sim in sims if sim < 0.92)
        meaning_sim = _meaning_similarity(
            [s["text"] for s in body], [rewritten.get(s["id"], s["text"]) for s in body]
        )
    else:
        depth = 0.0
        changed = 0
        meaning_sim = None

    try:
        import textstat
        grade = round(float(textstat.flesch_kincaid_grade(output)), 1)
    except Exception:
        grade = 0.0

    return {
        "status": "success",
        "text": output,
        "charged": True,
        "content_type": content_type,
        "stats": {
            "words_in": words_in,
            "words_out": len(output.split()),
            "depth_percent": depth,
            "changed_sentences": changed,
            "total_sentences": len(body),
            "readability_grade": grade,
            "meaning_similarity": meaning_sim,
        },
    }
