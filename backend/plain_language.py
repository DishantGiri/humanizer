"""Conservative English edits for use with or without a model."""

import re

# Keep literal spans out of prose edits, including quoted wording and citations.
LITERAL = re.compile(
    r'\$\$[\s\S]+?\$\$|\$[^$\n]+?\$|\\\(.+?\\\)|\\\[[\s\S]+?\\\]|'
    r'\b[\w]+(?: *[+*/^−-] *[\w]+)* *= *[\w]+(?: *[+*/^−-] *[\w]+)*|'
    r'https?://[^\s<>"]*[^\s<>".,;!?)]|[\w.+-]+@[\w.-]+\.\w+|'
    r'"[^"\n]+"|“[^”\n]+”|‘[^’\n]+’|(?<!\w)\'[^\'\n]+\'(?!\w)|'
    r'\x60[^\x60\n]+\x60|\[[^\]\n]*\d[^\]\n]*\]|\([^()\n]*\d[^()\n]*\)|\bMDTOK\d+X\b'
)

# Prefer short phrases with the same grammatical role. Avoid replacing isolated
# words with multiple senses, such as "address", "impact" or "leverage".
_PLAIN = {
    "in order to": "to", "prior to": "before", "subsequent to": "after",
    "at this point in time": "now", "at the present time": "now",
    "due to the fact that": "because", "owing to the fact that": "because",
    "despite the fact that": "although", "in the event that": "if",
    "in the near future": "soon", "on a daily basis": "every day",
    "on a regular basis": "regularly", "on a weekly basis": "every week",
    "for the purpose of": "for",
    "in the majority of cases": "in most cases", "a large number of": "many",
    "a wide variety of": "many different", "a wide range of": "many different",
    "is able to": "can", "are able to": "can",
    "we have the ability to": "we can", "they have the ability to": "they can",
    "it has the ability to": "it can", "you have the ability to": "you can",
    "make a decision about": "decide on", "made a decision about": "decided on",
    "make a decision": "decide", "made a decision": "decided",
    "conduct a review of": "review", "conducted a review of": "reviewed",
    "conduct an analysis of": "analyze", "conducted an analysis of": "analyzed",
    "provide assistance to": "help", "provided assistance to": "helped",
    "make use of": "use", "made use of": "used", "making use of": "using",
    "utilize": "use", "utilizes": "uses", "utilized": "used", "utilizing": "using",
    "utilise": "use", "utilises": "uses", "utilised": "used", "utilising": "using",
    "leverage cutting-edge technology": "use advanced technology",
    "leverage technology": "use technology", "leveraging technology": "using technology",
    "leverage our": "use our", "leverage their": "use their", "leverage the": "use the",
    "enhance productivity": "improve productivity", "in a timely manner": "promptly",
    "take into consideration": "consider", "took into consideration": "considered",
    "in close proximity to": "near", "in excess of": "more than",
    "in spite of the fact that": "although", "plays a crucial role in": "plays a key role in",
    "streamline workflows": "simplify workflows", "foster innovation": "encourage innovation",
    "foster synergy": "improve cooperation", "robust solution": "reliable solution",
    "comprehensive integration": "full integration", "increasingly pivotal": "more important",
    "plays a pivotal role in": "plays a key role in", "cutting-edge technology": "advanced technology",
    "approximately": "about", "numerous": "many", "additional information": "more information",
    "commence": "start", "commenced": "started", "commences": "starts",
    "in various ways": "in different ways", "at different price levels": "at different prices",
    "purchase the product": "buy the product",
    "is concerned with the rate at which": "looks at how fast",
    "helps in analyzing": "helps explain", "is used to determine": "is used to find",
    "particularly in": "especially in", "the vast majority of": "almost all of",
    "across the globe": "around the world",
    "one of the primary": "one of the main", "contributed to the development of": "helped develop",
    "coupled with": "together with", "burgeoning urban centers": "fast-growing cities",
    "a combination of": "a mix of", "a multitude of": "many",
    "is a subject of ongoing debate": "is still debated", "remains a topic of debate": "is still debated",
    "is of paramount importance": "is essential", "a pressing need": "an urgent need",
    "a crucial role": "a key role", "a pivotal role": "a key role",
    "a substantial amount of": "a large amount of", "a considerable amount of": "a large amount of",
    "provides individuals with": "gives people",
    "a diverse range of": "many different", "in today's world": "today",
}
_CONTRACTIONS = {
    "cannot": "can't", "do not": "don't", "does not": "doesn't", "did not": "didn't",
    "is not": "isn't", "are not": "aren't", "was not": "wasn't", "were not": "weren't",
    "will not": "won't", "would not": "wouldn't", "could not": "couldn't",
    "should not": "shouldn't", "have not": "haven't", "has not": "hasn't",
}


def _pattern(mapping):
    return re.compile(r"(?<![\w-])(?:" + "|".join(map(re.escape, sorted(mapping, key=len, reverse=True))) +
                      r")(?![\w-])", re.I)


WORDY = _pattern(_PLAIN)
_CONTRACT = _pattern(_CONTRACTIONS)
_OPENING = re.compile(
    r"^(?:(?:furthermore|moreover|additionally|in conclusion|to sum up|in summary|"
    r"in today['’]s fast-paced world),\s+|it is (?:important to note|worth noting) that\s+)+",
    re.I,
)
_BOUNDARY = re.compile(r"(?<=[.!?]) +(?=[A-Z])")
_ABBREVIATION = re.compile(r"(?:\b(?:Mr|Mrs|Ms|Dr|Prof|St|Jr|Sr|Fig|No|vs)|\b[A-Z])\.$")
_CLAUSE = re.compile(r", (and|but|so|yet) (?=(?:we|they|he|she|it|you|I) (?!and\b|or\b)\w+ )")


def sentences(text: str) -> list[str]:
    result = []
    start = 0
    for boundary in _BOUNDARY.finditer(text):
        if not _ABBREVIATION.search(text, start, boundary.start()):
            result.append(text[start:boundary.start()])
            start = boundary.end()
    result.append(text[start:])
    return result


def _upper_first(text: str) -> str:
    if len(text) > 1 and text[1].isupper():  # eBay, iOS
        return text
    return text[:1].upper() + text[1:]


def _replace(match, mapping):
    word = match.group()
    if match.string[match.end():].startswith(" only ") and word.lower().endswith(" not"):
        return word
    if word.isupper() or (not word.islower() and word[1:] != word[1:].lower()):
        return word
    replacement = mapping[word.lower()]
    return _upper_first(replacement) if word[0].isupper() else replacement


def _edit_sentence(sentence: str, casual: bool, limit: int) -> str:
    core = _OPENING.sub("", sentence)
    if core and core != sentence:
        sentence = _upper_first(core)
    sentence = WORDY.sub(lambda m: _replace(m, _PLAIN), sentence)
    if casual:
        # Positive contractions cannot stand alone at the end of a clause.
        sentence = re.sub(r"^(I am|We are|They are|You are) (?=[a-z])",
                          lambda m: {"I am": "I'm", "We are": "We're", "They are": "They're",
                                     "You are": "You're"}[m[1]] + " ", sentence)
        sentence = _CONTRACT.sub(lambda m: _replace(m, _CONTRACTIONS), sentence)
    sentence = re.sub(r" +— +([^—]+?) +— +", r", \1, ", sentence)
    sentence = re.sub(r"; (however|instead|otherwise|therefore), ", lambda m: ". " + m[1].title() + ", ", sentence)
    # Only split coordinated clauses that have an explicit subject. Avoid
    # breaking the scope of a condition, quotation, question or subordinate clause.
    if (len(sentence.split()) > limit and sentence.endswith(".")
            and not re.search(r"\b(if|unless|when|that|whether|because|although|while)\b|[():]", sentence, re.I)):
        for split in _CLAUSE.finditer(sentence):
            before, after = sentence[:split.start()], sentence[split.end():]
            if min(len(before.split()), len(after.split())) >= 6:
                second = _upper_first(after) if split[1] == "and" else split[1].title() + " " + after
                return before + ". " + second
    return sentence


def simplify(text: str, mode: str, intensity: float) -> str:
    """Edit line by line so short paragraphs, list markers and blank lines survive."""
    casual = mode in ("natural", "casual", "friendly", "creative")
    limit = 22 if mode in ("simple", "concise") or intensity >= 0.9 else 30 if intensity >= 0.5 else 40

    def edit_line(line: str) -> str:
        if not line.strip():
            return line
        # Use a single substitution pass when restoring, so literal contents
        # can never be mistaken for a second placeholder.
        spans = []
        def hide(match):
            spans.append(match.group())
            return f"\x00{len(spans)-1}\x00"

        if "\x00" in line:
            return line
        masked = LITERAL.sub(hide, line)
        output = " ".join(_edit_sentence(s, casual, limit) for s in sentences(masked))
        return re.sub(r"\x00(\d+)\x00", lambda m: spans[int(m[1])], output)

    return "\n".join(edit_line(line) for line in text.split("\n"))
