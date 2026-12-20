"""Per-request style references and local editing checks."""

from collections import Counter
import re
from typing import Annotated, Literal

from pydantic import BaseModel, Field, PrivateAttr, StringConstraints, model_validator

from plain_language import sentences

Label = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]
Sample = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1500)]
Keyword = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]

GENERIC = (
    "In today's fast-paced world", "It is important to note", "Furthermore", "Moreover",
    "In conclusion", "Delve into", "A testament to", "Rich tapestry", "Plays a crucial role",
    "Nestled in the heart of", "Breathtaking beauty", "Unforgettable experience",
    "Offers something for everyone",
)


class WritingSettings(BaseModel):
    reading_level: Label = ""
    use_profile: bool = False
    _profile: dict | None = PrivateAttr(default=None)
    _language: str = PrivateAttr(default="und")
    tone: Label = ""
    audience: Label = ""
    language: Label = ""
    word_count: int | None = Field(None, ge=1, le=5000)
    keywords: list[Keyword] = Field(default_factory=list, max_length=20)
    writing_samples: list[Sample] = Field(default_factory=list, max_length=5, repr=False)
    output_format: Literal["original", "short_essay", "social_post"] = "original"
    short_essay: bool = False
    social_post: bool = False

    @model_validator(mode="after")
    def _sync_output_format(self) -> "WritingSettings":
        if self.short_essay and self.social_post:
            raise ValueError("Choose one output format: short_essay or social_post.")
        if self.output_format == "short_essay":
            self.short_essay = True
        elif self.output_format == "social_post":
            self.social_post = True
        elif self.short_essay:
            self.output_format = "short_essay"
        elif self.social_post:
            self.output_format = "social_post"
        return self

    def author_profile(self) -> dict | None:
        if self._profile:
            return self._profile
        if self.writing_samples:
            self._profile = writing_profile(self.writing_samples)
        return self._profile

    def changed_keyword(self, source: str, draft: str) -> bool:
        return any(keyword_count(source, k) != keyword_count(draft, k) for k in self.keywords)

    def copied_sample(self, source: str, draft: str) -> bool:
        """Reject verbatim runs lifted from a sample and absent from the source."""
        if not self.writing_samples:
            return False
        def phrases(text):
            words = re.findall(r"\w+", text.casefold())
            return set(zip(*(words[i:] for i in range(6))))
        added = phrases(draft) - phrases(source)
        return any(added & phrases(sample) for sample in self.writing_samples)


def keyword_count(text: str, keyword: str) -> int:
    left = r"(?<!\w)" if keyword[0].isalnum() else ""
    right = r"(?!\w)" if keyword[-1].isalnum() else ""
    return len(re.findall(left + re.escape(keyword) + right, text))


def style_profile(text: str) -> dict:
    lines = [s for p in text.splitlines() if p.strip() for s in sentences(p.strip())]
    starts = Counter(s.split()[0].lower() for s in lines)
    return {
        "average_sentence_words": round(len(text.split()) / max(1, len(lines)), 1),
        "contractions": len(re.findall(r"\b\w+['’](?:t|s|re|ve|ll|m|d)\b", text, re.I)),
        "repeated_openings": [word for word, count in starts.most_common(5) if count > 1],
        "generic_phrases": [p for p in GENERIC if p.lower() in text.lower().replace("’", "'")],
    }


class ProfileSamples(BaseModel):
    samples: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]] = Field(
        min_length=1, max_length=5, repr=False,
    )


def detect_language(text: str) -> str:
    if len(text.split()) < 6 and len(text) < 32:
        return "und"
    from langdetect import DetectorFactory, LangDetectException, detect_langs
    DetectorFactory.seed = 0
    try:
        result = detect_langs(text[:5000])[0]
        return result.lang if result.prob >= .8 else "und"
    except LangDetectException:
        return "und"


# Only count known function words. Names, arbitrary phrases and source passages
# must never become part of a saved profile.
_CONNECTORS = set("and but yet so because while though however also then instead still although if or".split())


def writing_profile(samples: list[str], *, language: str | None = None) -> dict:
    text = "\n\n".join(samples)
    lines = [s for line in text.splitlines() for s in sentences(line.strip()) if s.strip()]
    words = re.findall(r"[^\W\d_]+(?:['’][^\W\d_]+)?", text.lower())
    lengths = [len(line.split()) for line in lines]
    count = max(len(words), 1)
    connectors = Counter(w for w in words if w in _CONNECTORS)
    first_person = sum(w in {"i", "me", "my", "we", "our", "us"} for w in words)
    second_person = sum(w in {"you", "your", "yours"} for w in words)
    contractions = len(re.findall(r"\b\w+['’](?:t|re|ve|ll|m|d)\b", text, re.I))
    return {
        "language": language or detect_language(text),
        "british_spellings": sum(w in {"colour", "centre", "organise", "behaviour", "favourite", "analyse", "travelling", "neighbour"} for w in words),
        "american_spellings": sum(w in {"color", "center", "organize", "behavior", "favorite", "analyze", "traveling", "neighbor"} for w in words),
        "formal_connectors": sum(w in {"therefore", "consequently", "nevertheless", "moreover", "furthermore", "thus"} for w in words),
        "sample_count": len(samples), "word_count": len(text.split()),
        "average_sentence_words": round(sum(lengths) / max(1, len(lines)), 1),
        "average_paragraph_words": round(len(text.split()) / max(1, len(re.split(r"\n\s*\n", text))), 1),
        "short_sentence_percent": round(100 * sum(n <= 8 for n in lengths) / max(1, len(lines))),
        "average_word_characters": round(sum(map(len, words)) / count, 1),
        "contractions": contractions,
        "contractions_per_100_words": round(contractions * 100 / count, 1),
        "first_person_per_100_words": round(first_person * 100 / count, 1),
        "second_person_per_100_words": round(second_person * 100 / count, 1),
        "connectors": [word for word, _ in connectors.most_common(5)],
        "punctuation_per_100_words": {symbol: round(text.count(symbol) * 100 / count, 1)
                                     for symbol in (",", "?", "!", ":", ";", "—")},
    }

def profile_comparison(profile: dict, output: str, language: str) -> dict:
    actual = writing_profile([output], language=language)
    keys = ("average_sentence_words", "average_paragraph_words", "short_sentence_percent",
            "contractions_per_100_words")
    return {key: {"profile": profile[key], "output": actual[key]} for key in keys}
