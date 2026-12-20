"""Style and author profile analyzer service."""

from __future__ import annotations

from typing import Any, Dict, Optional

from writing import GENERIC, WritingSettings, profile_comparison, style_profile, writing_profile


def analyze_style(
    text: str,
    settings: Optional[WritingSettings] = None,
    language: str = "en",
) -> Dict[str, Any]:
    """Compute style fingerprint and optional author profile alignment."""
    profile_stats = style_profile(text)
    author = settings.author_profile() if settings else None
    comparison = profile_comparison(author, text, language) if author else None
    return {
        "style": profile_stats,
        "author_comparison": comparison,
        "generic_phrase_count": len(profile_stats.get("generic_phrases", [])),
    }


def build_author_profile(samples: list[str], language: str | None = None) -> dict:
    """Delegate to writing_profile for clean, privacy-preserving numeric style stats."""
    return writing_profile(samples, language=language)
