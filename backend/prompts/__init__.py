"""Prompts package exporting prompt builders and cloakwriter_prompts."""

from services.prompt_manager import (
    _BASE_SYSTEM,
    _LEVEL_INSTRUCTIONS,
    _MODE_INSTRUCTIONS,
    build_grammar_prompt,
    build_naturalness_polish_prompt,
    build_rewrite_prompt,
    build_sentence_alternatives_prompt,
    build_targeted_section_prompt,
    build_verification_prompt,
    is_question_text,
)

__all__ = [
    "_BASE_SYSTEM",
    "_LEVEL_INSTRUCTIONS",
    "_MODE_INSTRUCTIONS",
    "build_grammar_prompt",
    "build_naturalness_polish_prompt",
    "build_rewrite_prompt",
    "build_sentence_alternatives_prompt",
    "build_targeted_section_prompt",
    "build_verification_prompt",
    "is_question_text",
]
