"""Per-request style references and local editing checks."""

from collections import Counter
import re
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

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
    tone: Label = ""
    audience: Label = ""
    language: Label = ""
    word_count: int | None = Field(None, ge=1, le=5000)
    keywords: list[Keyword] = Field(default_factory=list, max_length=20)
    writing_samples: list[Sample] = Field(default_factory=list, max_length=5, repr=False)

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
