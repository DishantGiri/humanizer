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
import statistics
from collections import Counter
from functools import lru_cache
from typing import Any, Dict, List, Literal, Optional, Set, Tuple

from pydantic import BaseModel, Field

from config import RewriteLevel, RewriteMode
from rewriter import TextRewriter, generation_budget
from services.grammar_checker import find_grammar_issues
from services.sentence_segmenter import split_sentences as _fallback_split_sentences
from services.simple_dictionary import load_cloakwriter_csv, load_simple_word_dictionary

logger = logging.getLogger(__name__)

MIN_UNIVERSAL_WORDS = 5
MAX_UNIVERSAL_WORDS = 10_000
CHUNK_TIMEOUT_SECONDS = 45.0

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
- Rhythm first: every paragraph needs at least one short sentence (4-9 words);
  vary the rest (medium, long, short). Never 3 sentences of similar length or
  same opening in a row. Vary paragraph length too; a 1-2 sentence paragraph is human.
- Openings: never repeat the same opening word twice in a row. Mix subject,
  time phrase, connector, question, and short fragment openings. Prefer a human
  actor (teams, managers, you, we where mode allows) over "it is", "there is",
  and "this has been driven by". Active voice default.
- Kill stock transitions. Prefer "But", "So", "Still", "In practice",
  "For example", "That said" — or no transition at all. "In conclusion" at most
  once; better: end with a direct final point.
- Plain words: use, help, show, buy, need, big, many, about. Ban list:
  utilize, facilitate, demonstrate, robust, seamless, landscape (metaphor),
  leverage, delve, crucial/vital/pivotal role, wide range of, when it comes to,
  in today's fast-paced world, game-changer, cutting-edge, unlock, elevate,
  and furthermore/moreover/additionally chains.
- Concrete over generic: keep every specific name, number, and example in the
  original; never flatten specifics (e.g. "Zoom, Slack, Teams") into vague labels
  ("communication platforms").
- Punctuation variety sparingly: an occasional dash aside, parentheses, or
  rhetorical question where content type allows; never in academic/legal modes.
- Contractions in Standard/Natural/Fluency/Creative/blog modes; never in
  Academic/Professional.
- Voice: blog = direct, second person; assignment = academic with varied rhythm,
  no slang; business = concise, confident. Never invent facts, opinions, or
  anecdotes the author did not provide.
- Never use invisible/zero-width characters, homoglyphs, or deliberate typos.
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
- MARKDOWN SAFETY: headings (#, ##) and bold (**text**) are STRUCTURE, not
  sentences. Never rewrite a heading, never count it as a sentence, never merge
  a heading into the following paragraph, never output # or ** inside a
  rewritten body sentence. Keep the same heading count/order; rewrite body only.
- LONG TEXT SAFETY: you only ever receive one chunk (max ~800 words). Rewrite
  only the sentence ids given. Never summarize, skip, or merge chunks. If a
  sentence is very long, split it into two shorter sentences with same meaning.
  Return JSON for every id, even if a sentence is a fragment.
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

SIGNAL_REPAIR_PROMPT = """Rewrite ONLY these flagged sentences so they read more naturally and human.
Fix every listed writing signal for each sentence:
{targets}

Rules:
- Keep meaning, facts, numbers, names, citations, placeholders and \u27e6P..\u27e7 tokens EXACT.
- Keep perfect grammar (plurals, agreement, articles, tense) and sentence type (? / !).
- Keep negation counts identical. Do not add new facts, opinions, examples, or deliberate typos.
- For rhythm/uniform length flags, you may split into one short (4-9 word) sentence plus one medium sentence inside the same rewritten string.
- Never flatten specific examples/names into generic terms.

Sentences (JSON): {originals}
Return JSON only: {{"sentences": [{{"id": 1, "paragraph": 1, "rewritten": "..."}}]}}"""

HARD_WORD_AND_SIGNAL_PROMPT = """Polish ONLY these sentences from an already-humanized draft so hard/formal words
become plain, everyday human words AND any listed writing-signal issues are fixed.

Targets per sentence:
{targets}

Rules:
- Replace the listed hard/formal words/phrases with plain, natural human English that
  fits the exact grammar, plural form, tense, and meaning of the sentence.
- Dictionary hints (e.g. "term -> plain") are SUGGESTIONS ONLY — if a hint sounds
  awkward, forced, or changes technical meaning, pick a better plain word or keep the original.
- Keep ALL facts, meaning, numbers, names, citations, placeholders and \u27e6P..\u27e7 tokens EXACT.
- Keep perfect grammar (plurals, agreement, articles, tense) and sentence type (? / !).
- Keep negation counts identical. Do not add new facts, opinions, examples, or typos.
- For rhythm/uniform length flags, you may split into one short (4-9 word) sentence plus
  one medium sentence inside the same rewritten string.
- Never repeat the same opening word as the previous sentence when fixing openings.
- Never flatten specific names/examples (e.g. Zoom, Slack, Teams) into generic terms.

Sentences (JSON): {originals}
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

# ---------- human-signal analyzer (pure Python, zero LLM/API cost) ----------
STOCK_TRANSITIONS: List[str] = [
    "in conclusion",
    "in addition",
    "furthermore",
    "moreover",
    "however",
    "as a result",
    "consequently",
    "nevertheless",
    "in today's fast-paced world",
    "it is important to note",
    "when it comes to",
    "plays a crucial role",
    "plays a vital role",
    "plays a pivotal role",
    "a wide range of",
    "in the realm of",
]
FORMAL_WORDS = {
    "utilize", "facilitate", "demonstrate", "robust", "seamless", "leverage",
    "delve", "crucial", "vital", "pivotal", "numerous", "approximately",
    "furthermore", "moreover", "consequently", "nevertheless", "landscape",
    "cutting-edge", "game-changer", "elevate", "unlock",
}
REPAIR_HINTS: Dict[str, str] = {
    "stock transition": "remove or replace with a natural connector (But, So, Still, In practice, That said), or none",
    "impersonal subject": "make the human actor explicit (teams, managers, you, we where mode allows), active voice",
    "passive voice": "rewrite in active voice if the actor is known",
    "over-formal vocabulary": "use plain everyday words (use, help, show, buy, need, big, many, about)",
    "uniform sentence rhythm (3 similar lengths)": "split or shorten to create one short 4-9 word sentence nearby",
    "repeated opening": "start with a different opening (subject, time phrase, connector, question, or short fragment)",
    "repeated phrase": "vary wording or use a pronoun/shorter reference where 100% clear",
}
_IMPERSONAL_RE = re.compile(
    r"\b(?:it is|there is|there are|this has been|has been driven|this transformation has been)\b",
    re.I,
)
_PASSIVE_RE = re.compile(
    r"\b(?:is|are|was|were|been|be|being)\s+(?:[a-z]+ly\s+)?[a-z]+(?:ed|en)\b",
    re.I,
)
_CONTRACTION_RE = re.compile(r"\b\w+['\u2019](?:t|s|re|ve|ll|d|m)\b", re.I)
SIGNAL_DISCLAIMER = "Internal writing-quality signal analysis, not an external AI detector score."


def analyze_human_signals(text: str) -> Dict[str, Any]:
    """Explain WHY text reads AI-like. Pure Python, zero LLM/API cost.

    Returns document-level rhythm/style metrics plus per-sentence flags with
    targeted repair hints. Writing-quality signal only — never a guarantee
    about any external AI detector.
    """
    cleaned = (text or "").strip()
    if not cleaned:
        return {
            "sentences": 0,
            "avg_sentence_words": 0.0,
            "sentence_length_stdev": 0.0,
            "short_sentence_percent": 0.0,
            "long_sentence_percent": 0.0,
            "passive_voice_percent": 0.0,
            "repeated_openings": {},
            "repeated_phrases": [],
            "repeated_3grams": [],
            "stock_transition_count": 0,
            "formal_word_percent": 0.0,
            "contraction_count": 0,
            "flags": [],
            "repair_hints": dict(REPAIR_HINTS),
            "disclaimer": SIGNAL_DISCLAIMER,
        }

    # Preserve block boundaries when splitting so headings/blank lines don't glue together.
    raw_sentences: List[str] = []
    for block in re.split(r"\n+", cleaned):
        b = block.strip()
        if not b or _TABLE_ROW_RE.match(b) or b.startswith("#"):
            continue
        b = re.sub(r"^\s*(?:[-*+\u2022]|\d+[.)]|>)\s+", "", b).strip()
        if not b:
            continue
        raw_sentences.extend(_segment_text(b))

    sentences = [s.strip() for s in raw_sentences if len(s.split()) >= 3]
    if not sentences:
        return {
            "sentences": 0,
            "avg_sentence_words": 0.0,
            "sentence_length_stdev": 0.0,
            "short_sentence_percent": 0.0,
            "long_sentence_percent": 0.0,
            "passive_voice_percent": 0.0,
            "repeated_openings": {},
            "repeated_phrases": [],
            "repeated_3grams": [],
            "stock_transition_count": 0,
            "formal_word_percent": 0.0,
            "contraction_count": 0,
            "flags": [],
            "repair_hints": dict(REPAIR_HINTS),
            "disclaimer": SIGNAL_DISCLAIMER,
        }

    lengths = [len(s.split()) for s in sentences]
    words = re.findall(r"[A-Za-z'\u2019-]+", cleaned.lower())
    openings_list = [re.sub(r"^[^A-Za-z0-9]+", "", s.split()[0].lower()) for s in sentences]
    openings = Counter(o for o in openings_list if o)

    ngrams4 = Counter(tuple(words[i : i + 4]) for i in range(max(0, len(words) - 3)))
    repeated4 = [" ".join(g) for g, c in ngrams4.most_common(20) if c >= 3][:10]
    ngrams3 = Counter(tuple(words[i : i + 3]) for i in range(max(0, len(words) - 2)))
    repeated3 = [
        " ".join(g) for g, c in ngrams3.most_common(30)
        if c >= 3 and not any(" ".join(g) in p4 for p4 in repeated4)
    ][:10]

    flags: List[Dict[str, Any]] = []
    passive_count = 0
    for i, s in enumerate(sentences):
        reasons: List[str] = []
        low = s.lower()
        if any(t in low for t in STOCK_TRANSITIONS):
            reasons.append("stock transition")
        if _IMPERSONAL_RE.search(low):
            reasons.append("impersonal subject")
        if _PASSIVE_RE.search(low):
            passive_count += 1
            reasons.append("passive voice")
        if sum(1 for w in re.findall(r"[a-z'-]+", low) if w in FORMAL_WORDS) >= 2:
            reasons.append("over-formal vocabulary")
        if (
            i >= 2
            and max(lengths[i], lengths[i - 1], lengths[i - 2]) >= 12
            and abs(lengths[i] - lengths[i - 1]) <= 3
            and abs(lengths[i - 1] - lengths[i - 2]) <= 3
        ):
            reasons.append("uniform sentence rhythm (3 similar lengths)")
        if i > 0 and openings_list[i] and openings_list[i] == openings_list[i - 1]:
            reasons.append("repeated opening")
        if repeated4 and any(p in low for p in repeated4):
            reasons.append("repeated phrase")
        if reasons:
            flags.append({"index": i, "sentence": s, "reasons": reasons})

    return {
        "sentences": len(sentences),
        "avg_sentence_words": round(statistics.mean(lengths), 1),
        "sentence_length_stdev": round(statistics.pstdev(lengths), 1) if len(lengths) > 1 else 0.0,
        "short_sentence_percent": round(100.0 * sum(1 for n in lengths if n <= 8) / len(lengths), 1),
        "long_sentence_percent": round(100.0 * sum(1 for n in lengths if n >= 25) / len(lengths), 1),
        "passive_voice_percent": round(100.0 * passive_count / len(sentences), 1),
        "repeated_openings": {k: v for k, v in openings.items() if v >= 3},
        "repeated_phrases": repeated4,
        "repeated_3grams": repeated3,
        "stock_transition_count": sum(cleaned.lower().count(t) for t in STOCK_TRANSITIONS),
        "formal_word_percent": round(100.0 * sum(1 for w in words if w in FORMAL_WORDS) / max(1, len(words)), 2),
        "contraction_count": len(_CONTRACTION_RE.findall(cleaned.lower())),
        "flags": flags,
        "repair_hints": dict(REPAIR_HINTS),
        "disclaimer": SIGNAL_DISCLAIMER,
    }


def _signals_improved(before: Dict[str, Any], after: Dict[str, Any]) -> bool:
    return (
        after["sentence_length_stdev"] > before["sentence_length_stdev"]
        or after["short_sentence_percent"] > before["short_sentence_percent"]
        or after["stock_transition_count"] < before["stock_transition_count"]
        or after["formal_word_percent"] < before["formal_word_percent"]
        or len(after["repeated_phrases"]) < len(before["repeated_phrases"])
        or len(after["flags"]) < len(before["flags"])
    )


def _signal_badness(sig: Dict[str, Any]) -> Tuple[int, int, float, int]:
    return (
        len(sig.get("flags") or []),
        int(sig.get("stock_transition_count") or 0),
        float(sig.get("formal_word_percent") or 0.0),
        len(sig.get("repeated_phrases") or []),
    )


def _is_better_signals(cand: Dict[str, Any], base: Dict[str, Any]) -> bool:
    c_bad, b_bad = _signal_badness(cand), _signal_badness(base)
    if c_bad != b_bad:
        return c_bad < b_bad
    return (cand["sentence_length_stdev"] + cand["short_sentence_percent"]) > (
        base["sentence_length_stdev"] + base["short_sentence_percent"]
    )


def _needs_signal_repair(before: Dict[str, Any], after: Dict[str, Any]) -> bool:
    if not after.get("flags"):
        return False
    if not _signals_improved(before, after):
        return True
    has_rep_open = bool(after.get("repeated_openings")) or any(
        "repeated opening" in f.get("reasons", []) for f in after["flags"]
    )
    return len(after["flags"]) >= 2 and (after.get("short_sentence_percent", 0.0) == 0.0 or has_rep_open)


# ---------- dictionary-guided hard-word hints (CloakWriter-Words.csv + JSON) ----------
@lru_cache(maxsize=1)
def _build_hard_word_lookup() -> Tuple[List[Tuple[str, str]], Dict[str, str]]:
    """Build (sorted_phrases, single_words) from CloakWriter-Words.csv + simple_words.json + FORMAL_WORDS."""
    phrase_map: Dict[str, str] = {}
    word_map: Dict[str, str] = {}

    try:
        dct = load_simple_word_dictionary()
        phrase_map.update({k.lower(): v for k, v in (dct.get("phrases") or {}).items() if k and v})
        word_map.update({k.lower(): v for k, v in (dct.get("words") or {}).items() if k and v})
    except Exception:
        pass

    try:
        for term, entry in load_cloakwriter_csv().items():
            action = (entry.get("action") or "").strip()
            plain = (entry.get("plain") or "").strip()
            if action not in ("Try", "Check context", "Rephrase") or not plain or plain.lower() == term:
                continue
            if " " in term:
                phrase_map.setdefault(term, plain)
            elif term.isalpha() and len(term) >= 4:
                word_map.setdefault(term, plain)
    except Exception:
        pass

    for fw in FORMAL_WORDS:
        word_map.setdefault(fw, "plain everyday word")

    phrases = sorted(phrase_map.items(), key=lambda kv: len(kv[0]), reverse=True)
    return phrases, word_map


def find_hard_word_hints(
    text: str,
    excluded_terms: Optional[Set[str]] = None,
    max_hits: int = 12,
) -> List[Dict[str, str]]:
    """Scan text for formal/hard words & phrases using the CloakWriter dictionary.

    Returns contextual hint dicts (never performs blind string replacement).
    Skips ALL-CAPS acronyms, protected tokens, and glossary/keyword terms.
    """
    if not text or not text.strip():
        return []
    phrases, word_map = _build_hard_word_lookup()
    if not phrases and not word_map:
        return []

    excluded_low = {t.strip().lower() for t in (excluded_terms or set()) if t and t.strip()}
    # Strip protected tokens before matching so placeholders are never scanned
    scan = re.sub(r"\u27e6P\d+\u27e7", " ", text)
    scan_low = scan.lower()
    hits: List[Dict[str, str]] = []
    seen: Set[str] = set()

    for phrase, hint in phrases:
        if len(hits) >= max_hits:
            break
        if phrase in excluded_low or phrase in seen or phrase not in scan_low:
            continue
        if re.search(r"\b" + re.escape(phrase) + r"\b", scan_low):
            seen.add(phrase)
            hits.append({"term": phrase, "hint": hint})

    if len(hits) < max_hits:
        for tok in re.findall(r"\b[A-Za-z][A-Za-z'-]{3,}\b", scan):
            if len(hits) >= max_hits:
                break
            if tok.isupper() and len(tok) > 1:
                continue
            low = tok.lower()
            if low in seen or low in excluded_low:
                continue
            hint = word_map.get(low)
            if hint and not any(low in p.split() for p in seen if " " in p):
                seen.add(low)
                hits.append({"term": low, "hint": hint})

    return hits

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
            ("thesis", "essay", "assignment", "argument", "counterargument", "this paper examines", "rubric", "semester", "professor", "bibliography"),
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


def clean_inline(text: str) -> str:
    """Strip inline markdown emphasis markers, keeping the words.

    Inline **bold** / *italic* / __underline__ inside body text must never reach
    the sentence splitter or LLM as raw markers. Code/links/math are already
    protected as ⟦P..⟧ tokens before this runs.
    """
    text = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", text)
    text = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"\1", text)
    text = re.sub(r"__([^_\n]+)__", r"\1", text)
    return text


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
                        "suffix": "",
                        "text": joined if is_prot else clean_inline(joined),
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
                title = m_head.group(2).strip()
                # "# **Title**" is the common ChatGPT paste format: strip bold markers
                # for safe processing and restore them losslessly on output.
                bold = len(title) >= 4 and title.startswith("**") and title.endswith("**")
                if bold:
                    title = title[2:-2].strip()
                blocks.append({
                    "kind": "heading",
                    "prefix": m_head.group(1) + ("**" if bold else ""),
                    "suffix": "**" if bold else "",
                    "text": title,
                    "passthrough": True,
                })
                continue

            if _TABLE_ROW_RE.match(line):
                _flush_para()
                blocks.append({
                    "kind": "table",
                    "prefix": "",
                    "suffix": "",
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
                    "suffix": "",
                    "text": item_text if is_prot else clean_inline(item_text),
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
                    "suffix": "",
                    "text": quote_text if is_prot else clean_inline(quote_text),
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
        suffix = str(block.get("suffix") or "")
        passthrough = bool(block.get("passthrough") or kind in ("heading", "table", "protected"))
        if passthrough:
            sid += 1
            sentences.append({
                "id": sid,
                "paragraph": p_idx,
                "text": block["text"],
                "kind": kind,
                "prefix": prefix,
                "suffix": suffix,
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
                "suffix": suffix if j == len(segs) - 1 else "",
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


def validate_sentence(
    orig: Dict[str, Any],
    rewritten: str,
    level: Level,
    *,
    min_depth_override: Optional[float] = None,
) -> List[str]:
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
    max_sim = 0.99 if min_depth_override == 0.0 else 0.97
    if sim > max_sim:
        fails.append("sentence unchanged")
    elif min_depth_override is None and 1 - sim < MIN_DEPTH[level] * 0.5:
        fails.append(f"change too shallow ({(1 - sim) * 100:.0f}%)")
    elif min_depth_override is not None and 1 - sim < min_depth_override:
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


def _reassemble_sentences(
    sentences: List[Dict[str, Any]],
    rewritten: Dict[int, str],
    store: Dict[str, str],
) -> str:
    block_texts: Dict[int, str] = {}
    block_kinds: Dict[int, str] = {}
    for s in sentences:
        p = s["paragraph"]
        prefix = s.get("prefix", "")
        suffix = s.get("suffix", "")
        block_kinds[p] = s.get("kind", "paragraph")
        if s.get("passthrough"):
            piece = f"{prefix}{s['text']}{suffix}"
        else:
            cand = (rewritten.get(s["id"]) or s["text"]).strip()
            if prefix and cand.startswith(prefix):
                cand = cand[len(prefix):].lstrip()
            piece = f"{prefix}{cand}{suffix}"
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
    return restore_spans("".join(parts), store)


def _match_flagged_targets(
    sentences: List[Dict[str, Any]],
    current_texts: Dict[int, str],
    store: Dict[str, str],
    flags: List[Dict[str, Any]],
    max_targets: int = 12,
) -> List[Tuple[Dict[str, Any], List[str]]]:
    """Match flagged sentence strings back to editable sentence records."""
    editable = [s for s in sentences if not s.get("passthrough") and len(s["text"].split()) >= 4]
    matched: List[Tuple[Dict[str, Any], List[str]]] = []
    seen_ids = set()
    for flag in flags:
        target_norm = re.sub(r"\s+", " ", flag["sentence"].strip()).lower()
        best_s: Optional[Dict[str, Any]] = None
        best_score = 0.0
        for s in editable:
            if s["id"] in seen_ids:
                continue
            cand_raw = current_texts.get(s["id"], s["text"])
            cand_restored = restore_spans(cand_raw, store)
            cand_norm = re.sub(r"\s+", " ", cand_restored.strip()).lower()
            if cand_norm == target_norm:
                best_s, best_score = s, 1.0
                break
            if target_norm in cand_norm or cand_norm in target_norm:
                score = 0.92
            else:
                score = _similarity(cand_norm, target_norm)
            if score > best_score:
                best_score, best_s = score, s
        if best_s is not None and best_score >= 0.80:
            seen_ids.add(best_s["id"])
            matched.append((best_s, list(flag["reasons"])))
            if len(matched) >= max_targets:
                break
    return matched


def _run_targeted_signal_repair_sync(
    targets: List[Tuple[Dict[str, Any], List[str]]],
    current_texts: Dict[int, str],
    req: SentenceHumanizeRequest,
    rewriter: TextRewriter,
    *,
    allow_small_edit: bool = False,
) -> Dict[int, str]:
    system = SYSTEM_PROMPT.format(
        mode_block=MODE_BLOCKS[req.mode],
        level_block=LEVEL_BLOCKS[req.level],
        preferences_block=_preferences_block(req),
    )
    target_lines = []
    originals = []
    for s, reasons in targets:
        hints = "; ".join(f"{r} ({REPAIR_HINTS.get(r, 'make phrasing natural')})" for r in reasons)
        target_lines.append(f"- id {s['id']}: {hints}")
        originals.append({"id": s["id"], "paragraph": s["paragraph"], "text": current_texts.get(s["id"], s["text"])})

    user = SIGNAL_REPAIR_PROMPT.format(
        targets="\n".join(target_lines),
        originals=json.dumps(originals, ensure_ascii=False),
    )
    temp = min(1.0, TEMPERATURE[req.level] + 0.1)
    with generation_budget():
        repaired = _call_llm_json(rewriter, system, user, temp, prefer_fallback=False)

    accepted: Dict[int, str] = {}
    min_depth = 0.0 if allow_small_edit else None
    for s, _ in targets:
        cand = repaired.get(s["id"])
        if not cand or not cand.strip():
            continue
        base_orig = {**s, "text": current_texts.get(s["id"], s["text"])}
        if not validate_sentence(base_orig, cand, req.level, min_depth_override=min_depth):
            accepted[s["id"]] = cand.strip()
    return accepted


def _run_hard_word_and_signal_pass_sync(
    targets: List[Dict[str, Any]],
    current_texts: Dict[int, str],
    req: SentenceHumanizeRequest,
    rewriter: TextRewriter,
) -> Dict[int, str]:
    """Single safe AI pass that turns dictionary-flagged hard words into plain human wording
    and fixes listed writing-signal flags. Validates every sentence before accepting."""
    system = SYSTEM_PROMPT.format(
        mode_block=MODE_BLOCKS[req.mode],
        level_block=LEVEL_BLOCKS[req.level],
        preferences_block=_preferences_block(req),
    )
    target_lines: List[str] = []
    originals: List[Dict[str, Any]] = []
    for t in targets:
        s = t["sentence"]
        parts: List[str] = []
        hw = t.get("hard_words") or []
        if hw:
            parts.append("hard words to simplify: " + ", ".join(f'"{h["term"]}" -> "{h["hint"]}"' for h in hw))
        reasons = t.get("signal_reasons") or []
        if reasons:
            parts.append("signals: " + "; ".join(f"{r} ({REPAIR_HINTS.get(r, 'make phrasing natural')})" for r in reasons))
        target_lines.append(f"- id {s['id']}: " + " | ".join(parts))
        originals.append({
            "id": s["id"],
            "paragraph": s["paragraph"],
            "previous": s.get("previous", ""),
            "text": current_texts.get(s["id"], s["text"]),
        })

    user = HARD_WORD_AND_SIGNAL_PROMPT.format(
        targets="\n".join(target_lines),
        originals=json.dumps(originals, ensure_ascii=False),
    )
    temp = min(1.0, TEMPERATURE[req.level] + 0.05)
    with generation_budget():
        repaired = _call_llm_json(rewriter, system, user, temp, prefer_fallback=False)

    accepted: Dict[int, str] = {}
    for t in targets:
        s = t["sentence"]
        cand = repaired.get(s["id"])
        if not cand or not cand.strip():
            continue
        base_orig = {**s, "text": current_texts.get(s["id"], s["text"])}
        if not validate_sentence(base_orig, cand, req.level, min_depth_override=0.0):
            accepted[s["id"]] = cand.strip()
    return accepted


def _collect_stage2_targets(
    sentences: List[Dict[str, Any]],
    current_texts: Dict[int, str],
    store: Dict[str, str],
    signals: Dict[str, Any],
    excluded_terms: Set[str],
    *,
    include_signals: bool,
    max_targets: int = 12,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]]]:
    """Collect editable sentences that have dictionary hard words and/or signal flags."""
    editable = [s for s in sentences if not s.get("passthrough") and len(s["text"].split()) >= 4]
    by_id: Dict[int, Dict[str, Any]] = {}
    all_hw_before: List[Dict[str, str]] = []
    seen_hw: Set[str] = set()

    for s in editable:
        cur = current_texts.get(s["id"], s["text"])
        hw = find_hard_word_hints(cur, excluded_terms=excluded_terms, max_hits=6)
        if hw:
            by_id[s["id"]] = {"sentence": s, "hard_words": hw, "signal_reasons": []}
            for item in hw:
                if item["term"] not in seen_hw:
                    seen_hw.add(item["term"])
                    all_hw_before.append(item)

    if include_signals and signals.get("flags"):
        for s, reasons in _match_flagged_targets(sentences, current_texts, store, signals["flags"], max_targets=max_targets):
            if s["id"] in by_id:
                by_id[s["id"]]["signal_reasons"] = reasons
            else:
                by_id[s["id"]] = {"sentence": s, "hard_words": [], "signal_reasons": reasons}

    ordered = [by_id[s["id"]] for s in editable if s["id"] in by_id][:max_targets]
    return ordered, all_hw_before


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
    signals_before = analyze_human_signals(req.text)

    protected, store = protect_spans(req.text)
    blocks = split_blocks(protected)
    sentences = build_sentences(blocks)
    glossary = build_glossary(req.text, req.keywords)
    excluded_terms = set(glossary) | set(req.keywords)
    chunks = chunk_sentences(sentences)
    rw = rewriter or TextRewriter()
    semaphore = asyncio.Semaphore(3)

    async def _run(chunk: List[Dict[str, Any]]) -> Dict[int, str]:
        async with semaphore:
            return await asyncio.wait_for(
                asyncio.to_thread(_rewrite_chunk_sync, chunk, req, glossary, rw, content_type),
                timeout=CHUNK_TIMEOUT_SECONDS,
            )

    try:
        results = await asyncio.gather(*(_run(c) for c in chunks))
    except asyncio.TimeoutError:
        logger.warning("Sentence humanize chunk timed out after %.0fs.", CHUNK_TIMEOUT_SECONDS)
        return {
            "status": "rewrite_failed",
            "charged": False,
            "content_type": content_type,
            "message": "The rewriting model took too long on a section. No usage was charged. Your text is unchanged — please retry.",
            "error_type": "TimeoutError",
        }
    except Exception as err:
        logger.warning("Sentence humanize provider failure (%s).", type(err).__name__)
        return {
            "status": "rewrite_failed",
            "charged": False,
            "content_type": content_type,
            "message": "We could not reach the rewriting model right now. No usage was charged. Your text is unchanged — please retry.",
            "error_type": type(err).__name__,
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

    output = _reassemble_sentences(sentences, rewritten, store)
    if "\u27e6P" in output:
        return {
            "status": "rewrite_failed",
            "charged": False,
            "content_type": content_type,
            "message": "Internal formatting error. No usage was charged.",
        }

    body = [s for s in sentences if not s.get("passthrough")]
    signals_after = analyze_human_signals(output)
    hard_words_before = find_hard_word_hints(output, excluded_terms=excluded_terms, max_hits=20)
    hard_words_after = hard_words_before
    hard_word_pass_applied = False
    targeted_repair_applied = False
    simplified_sentence_count = 0

    # Stage 2 (capped at 1 extra AI call):
    # Simplify any dictionary-flagged hard/formal words surviving in the Stage 1 AI output,
    # and fix signal flags when signals didn't improve or rhythm/repeated openings remain.
    want_signals = words_in >= 40 and _needs_signal_repair(signals_before, signals_after)
    if (
        body
        and req.mode != "academic"
        and content_type != "legal/policy"
        and (hard_words_before or want_signals)
    ):
        targets, _ = _collect_stage2_targets(
            sentences,
            rewritten,
            store,
            signals_after,
            excluded_terms,
            include_signals=want_signals,
        )
        if targets:
            try:
                patched = await asyncio.wait_for(
                    asyncio.to_thread(
                        _run_hard_word_and_signal_pass_sync,
                        targets,
                        rewritten,
                        req,
                        rw,
                    ),
                    timeout=CHUNK_TIMEOUT_SECONDS,
                )
            except Exception as err:
                logger.info("Stage 2 hard-word/signal pass skipped (%s).", type(err).__name__)
                patched = {}
            if patched:
                cand_map = {**rewritten, **patched}
                cand_output = _reassemble_sentences(sentences, cand_map, store)
                if "\u27e6P" not in cand_output:
                    cand_hw_after = find_hard_word_hints(cand_output, excluded_terms=excluded_terms, max_hits=20)
                    cand_signals = analyze_human_signals(cand_output)
                    hw_reduced = len(cand_hw_after) < len(hard_words_before)
                    sig_better = _is_better_signals(cand_signals, signals_after)
                    if hw_reduced or sig_better:
                        rewritten = cand_map
                        output = cand_output
                        hard_words_after = cand_hw_after
                        signals_after = cand_signals
                        simplified_sentence_count = len(patched)
                        hard_word_pass_applied = hw_reduced
                        targeted_repair_applied = sig_better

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
        "hard_word_pass_applied": hard_word_pass_applied,
        "simplified_sentence_count": simplified_sentence_count,
        "hard_words_before": hard_words_before,
        "hard_words_after": hard_words_after,
        "human_signals": {
            "before": signals_before,
            "after": signals_after,
            "improved": _signals_improved(signals_before, signals_after),
            "targeted_repair_applied": targeted_repair_applied,
            "disclaimer": SIGNAL_DISCLAIMER,
        },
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


async def fix_flagged_sentences(
    req: SentenceHumanizeRequest,
    rewriter: Optional[TextRewriter] = None,
) -> Dict[str, Any]:
    """One-click targeted repair: rewrite ONLY flagged sentences, keep everything else verbatim."""
    words_in = len(req.text.split())
    if words_in < MIN_UNIVERSAL_WORDS:
        return {
            "status": "too_short",
            "charged": False,
            "message": f"Add at least {MIN_UNIVERSAL_WORDS} words to analyze and fix.",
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

    if not signals_before["flags"]:
        return {
            "status": "success",
            "text": req.text,
            "charged": False,
            "content_type": content_type,
            "fixed_sentence_count": 0,
            "message": "No flagged sentences found.",
            "human_signals": {
                "before": signals_before,
                "after": signals_before,
                "improved": False,
                "targeted_repair_applied": False,
                "disclaimer": SIGNAL_DISCLAIMER,
            },
        }

    protected, store = protect_spans(req.text)
    blocks = split_blocks(protected)
    sentences = build_sentences(blocks)
    current_texts = {s["id"]: s["text"] for s in sentences}
    targets = _match_flagged_targets(sentences, current_texts, store, signals_before["flags"])
    if not targets:
        return {
            "status": "success",
            "text": req.text,
            "charged": False,
            "content_type": content_type,
            "fixed_sentence_count": 0,
            "message": "No editable flagged sentences matched.",
            "human_signals": {
                "before": signals_before,
                "after": signals_before,
                "improved": False,
                "targeted_repair_applied": False,
                "disclaimer": SIGNAL_DISCLAIMER,
            },
        }

    rw = rewriter or TextRewriter()
    try:
        patched = await asyncio.wait_for(
            asyncio.to_thread(
                _run_targeted_signal_repair_sync,
                targets,
                current_texts,
                req,
                rw,
                allow_small_edit=True,
            ),
            timeout=CHUNK_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        logger.warning("Fix-flagged pass timed out after %.0fs.", CHUNK_TIMEOUT_SECONDS)
        return {
            "status": "rewrite_failed",
            "charged": False,
            "content_type": content_type,
            "message": "The rewriting model took too long. No usage was charged. Your text is unchanged — please retry.",
            "error_type": "TimeoutError",
        }
    except Exception as err:
        logger.warning("Fix-flagged provider failure (%s).", type(err).__name__)
        return {
            "status": "rewrite_failed",
            "charged": False,
            "content_type": content_type,
            "message": "We could not reach the rewriting model right now. No usage was charged. Your text is unchanged — please retry.",
            "error_type": type(err).__name__,
        }

    if not patched:
        return {
            "status": "rewrite_failed",
            "charged": False,
            "content_type": content_type,
            "message": "No flagged sentences passed safety checks after editing. No usage was charged.",
        }

    cand_map = {**current_texts, **patched}
    output = _reassemble_sentences(sentences, cand_map, store)
    if "\u27e6P" in output:
        return {
            "status": "rewrite_failed",
            "charged": False,
            "content_type": content_type,
            "message": "Internal formatting error. No usage was charged.",
        }

    signals_after = analyze_human_signals(output)
    return {
        "status": "success",
        "text": output,
        "charged": True,
        "content_type": content_type,
        "fixed_sentence_count": len(patched),
        "human_signals": {
            "before": signals_before,
            "after": signals_after,
            "improved": _signals_improved(signals_before, signals_after),
            "targeted_repair_applied": True,
            "disclaimer": SIGNAL_DISCLAIMER,
        },
        "stats": {
            "words_in": words_in,
            "words_out": len(output.split()),
        },
    }
