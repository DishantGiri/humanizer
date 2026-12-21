"""Local consistency checks and readability ranking. These cannot verify facts."""

import re
from collections import Counter

from analyzer import calculate_grammar_score
from plain_language import LITERAL, WORDY, sentences

_NUMBER = re.compile(
    r"[+$£€−-]*\d+(?:[.,:/-]\d+)*(?:%|°[CF]|[a-zA-Z]+|\s+(?:ms|km|kg|mg|ml|cm|mm|"
    r"mph|GB|MB|TB|seconds?|minutes?|hours?|days?|weeks?|months?|years?|million|billion|trillion)\b)?"
)
_NEGATIVE = re.compile(r"\b(?:cannot|not|never|no|without|neither|nor|nothing|nobody|none)\b|n['’]t\b", re.I)
_SEMANTIC_NEGATION = re.compile(
    r"\b(?:cannot|not|never|no|without|neither|nor|nothing|nobody|none|"
    r"absence|absent|lack(?:s|ed|ing)?|unable|exclud\w*|free\s+of|[a-z]+-free|anaerobic)\b|n['’]t\b",
    re.I,
)
_CONTRASTIVE_NOT = re.compile(r"\b(?:not\s+(?:just|only|merely|simply))\b", re.I)
_BEYOND_ALT = re.compile(r"\b(?:more\s+than|goes?\s+beyond|beyond\s+(?:just|merely|being)?)\b", re.I)
_QUANTITY = re.compile(r"\b(?:zero|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
                       r"hundred|thousand|million|billion|trillion|half|double|triple)\b")
_DIRECTION = re.compile(r"\b(?:increas\w*|rose|risen|rises?|grew|grown|higher|more than|above|"
                        r"decreas\w*|fell|fallen|falls?|lower|less than|below)\b")
_DOWN = re.compile(r"decreas\w*|fell|fallen|falls?|lower|less than|below")
_QUALIFIER = re.compile(
    r"\b(?:may|might|could|must|should|perhaps|possibly|probably|likely|unlikely|"
    r"often|sometimes|usually|always|rarely|only|at least|at most|up to|unless|if)\b"
)
_STRICT_QUALIFIER = re.compile(r"\b(?:must|never|only|at least|at most|up to|unless)\b")
_DATE = re.compile(
    r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b"
)
_RELATIVE_DATE = re.compile(
    r"\b(?:(?:last|next|this|previous|following|coming|past)\s+"
    r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|week|month|year|quarter|"
    r"january|february|march|april|may|june|july|august|september|october|november|december)"
    r"|yesterday|tomorrow|today)\b"
)
_VIEWPOINT = (
    re.compile(r"\b(?:i|me|my|mine|myself)\b", re.I),
    re.compile(r"\b(?:we|our|ours|us|ourselves)\b", re.I),
    re.compile(r"\b(?:you|your|yours|yourself|yourselves)\b", re.I),
)
_SCOPE = re.compile(r"\b(?:everyone|everybody|anyone|anybody|everything|anything|all people)\b", re.I)

_COMMON_CAPS = {
    "However", "Therefore", "Moreover", "Furthermore", "Additionally", "Meanwhile",
    "Instead", "Finally", "Overall", "Consequently", "Nevertheless", "Nonetheless",
    "First", "Second", "Third", "Yes", "No", "The", "A", "An", "In", "On", "At",
    "To", "For", "Of", "By", "With", "As", "If", "When", "While", "Although",
    "Because", "Since", "It", "They", "We", "You", "He", "She", "This", "That",
    "These", "Those", "But", "And", "Or", "So", "Yet", "Nor", "Not",
}

_GENERIC_GEO_CAPS = {
    "Hills", "Hill", "Range", "Valley", "Plains", "Plain", "River", "Lake",
    "Park", "City", "Town", "District", "Province", "State", "Country",
    "Region", "Street", "Road", "Avenue", "Highway", "Highways", "Chowk",
    "Square", "Mountain", "Mountains", "Foothills", "University", "College",
    "School", "Hospital", "Temple", "Center", "Centre", "Department", "Committee",
}


def protected_facts(text: str) -> dict:
    """Collect reminders for the editor without inferring new facts."""
    return {
        "relative_dates": _RELATIVE_DATE.findall(text.lower()),
        "dates": _DATE.findall(text),
        "numbers": _NUMBER.findall(text),
        "viewpoints": [name for name, pattern in zip(("I", "we", "you"), _VIEWPOINT)
                       if pattern.search(LITERAL.sub(" ", text))],
    }


_META = re.compile(
    r"(^|\n)(?:sure[!,]|as an ai\b|here(?:'s| is) (?:your|the) (?:rewrit|revis)|"
    r"analysis:|word count:|<[/]?(?:source|draft|think)>|\x60{3})", re.I
)
_STOP = set("the a an and or but as of for on at from that with this in to by are is was were has have had "
            "can will it its they their our you your we i be been being".split())


def _content(text: str) -> set[str]:
    return set(re.findall(r"[^\W\d_]+", text.casefold())) - _STOP


def _qualifiers(text: str, strict_only: bool = False) -> list[str]:
    text = text.lower().replace("in the event that", "if")
    cleaned = re.sub(r"n['’]t\b", " not", text)
    pattern = _STRICT_QUALIFIER if strict_only else _QUALIFIER
    return pattern.findall(cleaned)


def _directions(text: str) -> set[bool]:
    return {bool(_DOWN.fullmatch(word)) for word in _DIRECTION.findall(text.lower())}


def _names(text: str, allow_reorder: bool = False) -> set[str]:
    """Acronyms, mixed-case brands and capitalized words inside sentences."""
    skip = _COMMON_CAPS | (_GENERIC_GEO_CAPS if allow_reorder else set())
    return {
        m[0] for m in re.finditer(r"\b[A-Z][a-zA-Z]+\b", text)
        if m[0] not in skip and (
            m[0].isupper() or not m[0].istitle()
            or (m.start() > 0 and text[:m.start()].rstrip(" \t")[-1:] not in ".?!\n:>\"“;—")
        )
    }


def consistency_issue(source: str, candidate: str, allow_reorder: bool = False, format_override: bool = False) -> str | None:
    """Return the first sign of a risky rewrite, with no text from the document."""
    if not candidate.strip():
        return "Empty rewrite."
    if candidate == source:
        return None
    if _META.search(candidate) and not _META.search(source):
        return "Unexpected model commentary."
    if Counter(LITERAL.findall(source)) != Counter(LITERAL.findall(candidate)):
        return "A quotation, citation, link, formula or code span changed."
    if (Counter(_NUMBER.findall(source)) != Counter(_NUMBER.findall(candidate))
            or Counter(_DATE.findall(source)) != Counter(_DATE.findall(candidate))
            or (not allow_reorder and Counter(_QUANTITY.findall(source.lower())) != Counter(_QUANTITY.findall(candidate.lower())))):
        return "A number, unit or date changed."
    if Counter(_RELATIVE_DATE.findall(source.lower())) != Counter(_RELATIVE_DATE.findall(candidate.lower())):
        return "Keep relative dates and time references intact."
    original_prose, draft_prose = LITERAL.sub(" ", source), LITERAL.sub(" ", candidate)
    for idx, p in enumerate(_VIEWPOINT):
        orig_hits = p.findall(original_prose)
        draft_hits = p.findall(draft_prose)
        if allow_reorder and idx == 1:
            # Allow dropping a single generic inclusive "us"/"our" (e.g., "the world around us"),
            # while still rejecting invented "we"/"our" or dropping repeated first-person plural actors.
            if (not orig_hits and draft_hits) or (len(orig_hits) > 1 and not draft_hits):
                return "Restore the original speaker and point of view. Keep the original actors."
        elif bool(orig_hits) != bool(draft_hits):
            return "Restore the original speaker and point of view. Keep the original actors."
    if Counter(_SCOPE.findall(original_prose.lower())) != Counter(_SCOPE.findall(draft_prose.lower())):
        return "Restore who or what the statement applies to. Do not generalize the group."
    before, after = _directions(source), _directions(candidate)
    if before and after and before != after:
        return "A comparison may have been reversed."
    if not allow_reorder and len(_NEGATIVE.findall(source)) != len(_NEGATIVE.findall(candidate)):
        return "A negative statement may have changed."
    if allow_reorder and (bool(_SEMANTIC_NEGATION.search(source)) != bool(_SEMANTIC_NEGATION.search(candidate))):
        # Allow contrastive idioms like "not just X, but Y" -> "more than X; Y" / "beyond X"
        src_stripped_neg = _CONTRASTIVE_NOT.sub("", source)
        cand_stripped_neg = _CONTRASTIVE_NOT.sub("", candidate)
        contrastive_equiv = (
            bool(_CONTRASTIVE_NOT.search(source))
            and not _SEMANTIC_NEGATION.search(src_stripped_neg)
            and bool(_BEYOND_ALT.search(candidate))
        )
        if not contrastive_equiv and (bool(_SEMANTIC_NEGATION.search(src_stripped_neg)) != bool(_SEMANTIC_NEGATION.search(cand_stripped_neg))):
            return "A negative statement may have changed."
    if allow_reorder:
        if Counter(_qualifiers(source, strict_only=True)) != Counter(_qualifiers(candidate, strict_only=True)):
            return "A condition or degree of certainty changed."
    else:
        if Counter(_qualifiers(source, strict_only=True)) != Counter(_qualifiers(candidate, strict_only=True)):
            return "A condition or degree of certainty changed."
        # Preserve hedging/uncertainty presence (e.g. "might"/"may"/"could"/"perhaps") without
        # rejecting natural synonym swaps like "often" -> "frequently" or "usually" -> "typically".
        _hedge_re = re.compile(r"\b(?:may|might|could|perhaps|possibly|probably|likely|unlikely)\b", re.I)
        if bool(_hedge_re.search(source)) != bool(_hedge_re.search(candidate)):
            return "A condition or degree of certainty changed."
    src_trim, cand_trim = source.strip(), candidate.strip()
    if src_trim.count("?") != cand_trim.count("?") or (src_trim.endswith("?") and not cand_trim.endswith("?")):
        return "A question changed."
    if src_trim.endswith((".", "!")) and not cand_trim.endswith((".", "!", '"', "”", "'", "’", ")", "]")):
        return "The rewrite may be incomplete."
    if not format_override and (source.count("**") != candidate.count("**") or source.count("](") != candidate.count("](")):
        return "Inline formatting changed."
    name_target_cand = re.sub(r"^#\s+[^\n]+\n*", "", candidate.strip()) if format_override else candidate
    # Ensure original proper nouns stay present in the rewritten output without rejecting
    # harmless explanatory acronyms or case changes like "Highway" -> "highways".
    cand_lower_words = {w.lower() for w in re.findall(r"\b\w+\b", candidate)}
    missing_src_names = {
        n for n in _names(source, allow_reorder=allow_reorder)
        if n.lower() not in cand_lower_words
    }
    if missing_src_names:
        return "A name or acronym may have changed."
    if not allow_reorder:
        # Also catch direct proper-noun subject substitution in the exact same position
        # (e.g. "Nora checked the totals." -> "Ben checked the totals."), without falsely
        # flagging conjunctions/adverbs/modifiers ("Unlike" -> "While", "Today," -> "Nowadays,").
        _NON_SUBJECT_OPENERS = _COMMON_CAPS | {
            "Unlike", "Like", "Despite", "During", "Within", "Without", "Through",
            "Across", "Around", "Between", "Among", "Beyond", "Before", "After",
            "Until", "Whereas", "Though", "Today", "Nowadays", "Soon", "Later",
            "Often", "Usually", "Sometimes", "Always", "Never", "Many", "Most",
            "Some", "Several", "Few", "Both", "Each", "Every", "All", "Other",
            "Another", "Such", "Here", "There", "Then", "Thus", "Hence", "Even",
            "Only", "Just", "Simply", "Also", "Still", "Plus", "Next", "Last",
            "Typically", "Generally", "Frequently", "Mostly", "Mainly", "Primarily",
            "Notably", "Clearly", "Similarly", "Conversely", "Specifically",
            "Especially", "Particularly", "Eventually", "Initially", "Previously",
            "Currently", "Recently", "Ultimately", "Actually", "Indeed", "Besides",
            "Otherwise", "While", "When", "Where", "Whether", "Since", "Because",
            "Although", "Now", "Once", "If", "As",
        }
        src_sents, cand_sents = sentences(source), sentences(candidate)
        if len(src_sents) == len(cand_sents):
            for a, b in zip(src_sents, cand_sents):
                left, right = a.split(), b.split()
                if (
                    len(left) >= 3 and len(right) >= 3
                    and left[1:3] == right[1:3] and left[0] != right[0]
                    and left[0].istitle() and right[0].istitle()
                    and not left[0].endswith(",") and not right[0].endswith(",")
                    and left[0].rstrip(",;:.") not in _NON_SUBJECT_OPENERS
                    and right[0].rstrip(",;:.") not in _NON_SUBJECT_OPENERS
                    and left[1].lower() not in {"and", "or", "but", "of", "in", "on", "at", "to", "for", "with", "as", "by", "from"}
                    and not left[0].lower().endswith(("ing", "ly", "al", "ic", "ous", "ive"))
                ):
                    return "The subject may have changed."
    return None


def candidate_issue(source: str, candidate: str, allow_reorder: bool = False, format_override: bool = False) -> str | None:
    issue = consistency_issue(source, candidate, allow_reorder=allow_reorder, format_override=format_override)
    if issue or source == candidate:
        return issue
    before, after = len(source.split()), len(candidate.split())
    min_ratio = 0.35 if format_override else (0.40 if allow_reorder else 0.50)
    max_words = (
        max(before + 60, before * 1.90)
        if format_override
        else (max(before + 15, before * 1.55) if allow_reorder else max(before + 10, before * 1.40))
    )
    if after < min_ratio * before or after > max_words:
        return "Large change in length."
    original, revision = _content(source), _content(candidate)
    min_vocab_overlap = 0.12 if allow_reorder else 0.18
    if len(original & revision) < max(len(original), len(revision)) * min_vocab_overlap:
        return "Too little shared vocabulary."
    if not allow_reorder:
        for a, b in ((source, revision), (candidate, original)):
            for sentence in sentences(a):
                words = _content(sentence)
                # Only reject substantial sentences with zero shared content words (allows short natural rewrites)
                if len(words) >= 4 and not words & b:
                    return "A sentence may have been lost or added."
    counts = Counter(sentences(source))
    if any(n > max(1, counts[s]) for s, n in Counter(sentences(candidate)).items()):
        return "Repeated sentence."
    return None


def reading_cost(text: str, simple: bool, preserve_register: bool = False) -> float:
    """Lower is better. Don't reward fragments or padding to hit a target length."""
    _, errors = calculate_grammar_score(text)
    lengths = [len(s.split()) for s in sentences(text)]
    limit = 20 if simple else (32 if preserve_register else 26)
    crowded = sum(max(0, n - limit) for n in lengths)
    long_word_weight = 0.05 if preserve_register else 0.35
    long_words = len(re.findall(r"\b[a-zA-Z]{10,}\b", text))
    return 8 * errors + 2 * len(WORDY.findall(text)) + crowded * 0.35 + long_words * long_word_weight
