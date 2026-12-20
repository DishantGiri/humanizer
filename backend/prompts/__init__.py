"""Prompts package exporting prompt builders and cloakwriter_prompts."""

from prompts.cloakwriter_prompts import ACADEMIC_SYSTEM_PROMPT
from prompts.research_paraphrasing import (
    PARAPHRASING_TECHNIQUES,
    RESEARCH_PARAPHRASING_PROMPT,
    TECHNIQUE_GUIDE_COMPACT,
)
from prompts.cloakwriter_v5 import (
    CLOAKWRITER_MASTER_PROMPT,
    DEFAULT_SETTINGS,
    EDITING_LEVELS,
    EDITORIAL_REVIEW_PROMPT,
    WRITING_MODES,
    build_editorial_review_messages,
    build_humanizer_messages,
    detect_content_type,
)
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
    "ACADEMIC_SYSTEM_PROMPT",
    "CLOAKWRITER_MASTER_PROMPT",
    "PARAPHRASING_TECHNIQUES",
    "RESEARCH_PARAPHRASING_PROMPT",
    "TECHNIQUE_GUIDE_COMPACT",
    "DEFAULT_SETTINGS",
    "EDITING_LEVELS",
    "EDITORIAL_REVIEW_PROMPT",
    "WRITING_MODES",
    "_BASE_SYSTEM",
    "_LEVEL_INSTRUCTIONS",
    "_MODE_INSTRUCTIONS",
    "build_editorial_review_messages",
    "build_grammar_prompt",
    "build_humanizer_messages",
    "build_naturalness_polish_prompt",
    "build_rewrite_prompt",
    "build_sentence_alternatives_prompt",
    "build_targeted_section_prompt",
    "build_verification_prompt",
    "detect_content_type",
    "is_question_text",
]
