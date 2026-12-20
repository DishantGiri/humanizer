"""
Offline deterministic candidate generator implementing the four research paraphrasing techniques:
  1. Contextual synonym replacement (safe multi-word + optional cached WordNet)
  2. Morphological / word-form transformation (nominalization <-> direct verb + optional lemminflect)
  3. Active <-> passive voice transformation (conservative single-clause patterns + optional spaCy)
  4. Word-order transformation (repositioning trailing means/time/conditional phrases)

Candidates are independent (never chained blindly) and intended to be filtered by
`services.candidate_selector.select_best_candidate()`.
Never downloads NLTK/spaCy resources at runtime.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

# Technique 1 — Conservative contextual phrase/word alternatives (preserving register & meaning)
_SYNONYM_PAIRS: List[Tuple[str, str]] = [
    (r"\bsignificantly improved\b", "considerably enhanced"),
    (r"\bsignificantly increased\b", "substantially raised"),
    (r"\bsignificantly reduced\b", "markedly lowered"),
    (r"\bplay a (?:major|key|central|crucial) role in\b", "strongly influence"),
    (r"\bin order to\b", "to"),
    (r"\bdue to the fact that\b", "because"),
    (r"\ba large number of\b", "many"),
    (r"\ba wide range of\b", "diverse"),
    (r"\butiliz(e|es|ed|ing)\b", r"us\1"),
    (r"\bassist(s|ed|ing)?\b", r"help\1"),
    (r"\bdemonstrat(e|es|ed|ing)\b", r"show\1"),
    (r"\bobtain(s|ed|ing)?\b", r"gain\1"),
    (r"\bcommenc(e|es|ed|ing)\b", r"begin\1"),
    (r"\brequires\b", "needs"),
    (r"\bapproximately\b", "roughly"),
    (r"\bsubsequently\b", "later"),
    (r"\bprimarily\b", "mainly"),
    (r"\bessential\b", "crucial"),
]

# Technique 2 — Nominalization <-> direct verb (morphological / word-form transformation)
_WORD_FORM_RULES: List[Tuple[str, str]] = [
    (r"\bconducted an analysis of\b", "analyzed"),
    (r"\bconduct an analysis of\b", "analyze"),
    (r"\bperformed an analysis of\b", "analyzed"),
    (r"\bperformed an evaluation of\b", "evaluated"),
    (r"\bmade a decision to\b", "decided to"),
    (r"\bmake a decision to\b", "decide to"),
    (r"\breached an agreement on\b", "agreed on"),
    (r"\bprovided an explanation of\b", "explained"),
    (r"\bprovide an explanation of\b", "explain"),
    (r"\bgave a demonstration of\b", "demonstrated"),
    (r"\bgave a description of\b", "described"),
    (r"\bcarried out an investigation of\b", "investigated"),
    (r"\bcarry out an investigation of\b", "investigate"),
    (r"\btook into consideration\b", "considered"),
    (r"\btake into consideration\b", "consider"),
    (r"\bhad an effect on\b", "affected"),
    (r"\bhas an effect on\b", "affects"),
    (r"\bmade an improvement to\b", "improved"),
    (r"\boffered assistance to\b", "assisted"),
    (r"\bwas successful in\b", "succeeded in"),
]

# Technique 3 — Conservative single-clause voice transformations
_PASSIVE_BY_RE = re.compile(
    r"^(?P<obj>[A-Z][^.?!,;:]{1,70}?)\s+(?P<aux>was|were)\s+(?P<verb>[a-z]+ed)\s+by\s+(?P<agent>[A-Za-z][^.?!,;:]{1,50}?)(?P<punct>[.!?])$"
)
_ACTIVE_PAST_RE = re.compile(
    r"^(?P<subj>[A-Z][a-zA-Z]+(?:\s+[a-zA-Z]+){0,2})\s+(?P<verb>[a-z]+ed)\s+(?P<obj>(?:a|an|the)\s+[^.?!,;:]{2,65}?)(?P<punct>[.!?])$"
)

# Technique 4 — Trailing adverbial / means / time / conditional clause fronting
_TRAILING_CLAUSE_RE = re.compile(
    r"^(?P<main>[A-Z][^.?!]{10,110}?)\s+(?P<clause>(?:through|by|during|after|before|when|while|because|although|using|without)\s+[^.?!,;:]{4,60})(?P<punct>[.!?])$"
)


def _match_case(original: str, replacement: str) -> str:
    if original.isupper():
        return replacement.upper()
    if original[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement


def _is_plural_noun_phrase(phrase: str) -> bool:
    words = phrase.strip().split()
    if not words:
        return False
    last = words[-1].lower()
    if last.endswith(("ss", "us", "is")):
        return False
    return last.endswith("s") and len(last) > 3


@lru_cache(maxsize=1)
def _has_cached_wordnet() -> bool:
    try:
        import nltk.data
        nltk.data.find("corpora/wordnet")
        return True
    except Exception:
        return False


def _transform_synonyms(sentence: str) -> Optional[str]:
    out = sentence
    changed = False
    for pattern, repl in _SYNONYM_PAIRS:
        def _sub(match: re.Match, r: str = repl) -> str:
            nonlocal changed
            expanded = match.expand(r)
            result = _match_case(match.group(0), expanded)
            if result.lower() != match.group(0).lower():
                changed = True
            return result
        out = re.sub(pattern, _sub, out, flags=re.IGNORECASE)
    return out if changed and out != sentence else None


def _transform_word_form(sentence: str) -> Optional[str]:
    out = sentence
    changed = False
    for pattern, repl in _WORD_FORM_RULES:
        def _sub(match: re.Match, r: str = repl) -> str:
            nonlocal changed
            result = _match_case(match.group(0), r)
            changed = True
            return result
        out = re.sub(pattern, _sub, out, flags=re.IGNORECASE)
    return out if changed and out != sentence else None


def _transform_voice(sentence: str) -> Optional[str]:
    s = sentence.strip()
    # Passive -> Active (e.g. "A new method was developed by scientists." -> "Scientists developed a new method.")
    pm = _PASSIVE_BY_RE.match(s)
    if pm:
        obj = pm.group("obj")
        agent = pm.group("agent").strip()
        verb = pm.group("verb")
        punct = pm.group("punct")
        first_obj = obj.split()[0]
        obj_lower = obj if (len(first_obj) > 1 and first_obj.isupper()) else obj[:1].lower() + obj[1:]
        return f"{agent[:1].upper() + agent[1:]} {verb} {obj_lower}{punct}"

    # Active -> Passive (e.g. "Scientists developed a new method for detecting diseases."
    # -> "A new method for detecting diseases was developed by scientists.")
    am = _ACTIVE_PAST_RE.match(s)
    if am:
        subj = am.group("subj").strip()
        verb = am.group("verb")
        obj = am.group("obj").strip()
        punct = am.group("punct")
        if subj.lower() in {"they", "we", "he", "she", "it", "i", "you", "this", "that", "these", "those", "there", "however"}:
            return None
        if subj.lower() in {"people", "users", "teams"} and len(obj.split()) < 2:
            return None
        aux = "were" if _is_plural_noun_phrase(obj.split(" for ")[0].split(" in ")[0]) else "was"
        first_subj = subj.split()[0]
        subj_lower = subj if (len(first_subj) > 1 and first_subj.isupper()) else subj[:1].lower() + subj[1:]
        return f"{obj[:1].upper() + obj[1:]} {aux} {verb} by {subj_lower}{punct}"

    return None


def _transform_word_order(sentence: str) -> Optional[str]:
    s = sentence.strip()
    if "," in s:
        return None
    m = _TRAILING_CLAUSE_RE.match(s)
    if not m:
        return None
    main = m.group("main").strip()
    clause = m.group("clause").strip()
    punct = m.group("punct")
    # Preserve proper nouns at the start of `main`
    main_first = main.split()[0]
    keep_cap = len(main_first) > 1 and (main_first.isupper() or not main_first.islower()) and main_first in {"I", "Nepal", "Butwal", "Google", "Python"}
    main_out = main if keep_cap else (main[:1].lower() + main[1:])
    clause_out = clause[:1].upper() + clause[1:]
    return f"{clause_out}, {main_out}{punct}"


def generate_research_candidates(sentence: str) -> List[Dict[str, str]]:
    """
    Generate independent candidate paraphrases for a single English sentence
    across the 4 research techniques. Returns items shaped for `select_best_candidate()`.
    """
    if not sentence or len(sentence.strip().split()) < 4:
        return []

    candidates: List[Dict[str, str]] = []
    seen: set[str] = {sentence.strip().lower()}

    generators = (
        ("research_synonym", _transform_synonyms),
        ("research_word_form", _transform_word_form),
        ("research_voice", _transform_voice),
        ("research_word_order", _transform_word_order),
    )

    for model_tag, fn in generators:
        try:
            rewritten = fn(sentence)
        except Exception:
            continue
        if rewritten and rewritten.strip().lower() not in seen:
            seen.add(rewritten.strip().lower())
            candidates.append({"text": rewritten.strip(), "model": model_tag})

    return candidates
