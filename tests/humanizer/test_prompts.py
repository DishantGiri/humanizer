"""Tests verifying system prompt loading, V3/V5/Academic prompt builders, and 720-case prompt matrix integrity."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from config import RewriteLevel, RewriteMode
from prompts import (
    ACADEMIC_SYSTEM_PROMPT,
    CLOAKWRITER_MASTER_PROMPT,
    build_naturalness_polish_prompt,
    build_rewrite_prompt,
)
from prompts.cloakwriter_prompts import build_messages, build_review_messages, build_system_prompt
from prompts.cloakwriter_v5 import (
    EDITING_LEVELS,
    EDITORIAL_REVIEW_PROMPT,
    WRITING_MODES,
    build_editorial_review_messages,
    build_humanizer_messages,
)

DATASET = json.loads((Path(__file__).parent / "test_dataset.json").read_text(encoding="utf-8"))


def test_all_24_v3_and_v5_prompts_are_distinct():
    v3_prompts = {
        build_system_prompt(mode=m, level=l)
        for m in ("standard", "fluency", "natural", "professional", "academic", "creative")
        for l in ("light", "balanced", "advanced", "ultra")
    }
    v5_prompts = {
        build_humanizer_messages("Sample source sentence for verification.", mode=m, level=l)[0]["content"]
        for m in WRITING_MODES
        for l in EDITING_LEVELS
    }
    assert len(v3_prompts) == 24
    assert len(v5_prompts) == 24


def test_academic_and_ultra_prompt_routing():
    sample = DATASET["documents"][3]["text"]
    acad_sys, acad_usr = build_rewrite_prompt(sample, RewriteMode.ACADEMIC, RewriteLevel.HEAVY)
    assert ACADEMIC_SYSTEM_PROMPT in acad_sys
    assert '"mode": "academic"' in acad_usr

    ultra_sys, ultra_usr = build_rewrite_prompt(sample, RewriteMode.NATURAL, RewriteLevel.ULTRA)
    assert CLOAKWRITER_MASTER_PROMPT in ultra_sys
    assert '"intensity": "ultra"' in ultra_usr
    assert '"content_type":' in ultra_usr

    rev_sys, _ = build_naturalness_polish_prompt(sample, sample, RewriteMode.NATURAL, RewriteLevel.ULTRA)
    assert EDITORIAL_REVIEW_PROMPT in rev_sys


def test_720_prompt_cases_build_without_error():
    modes = [RewriteMode.STANDARD, RewriteMode.FLUENCY, RewriteMode.NATURAL, RewriteMode.PROFESSIONAL, RewriteMode.ACADEMIC, RewriteMode.CREATIVE]
    levels = [RewriteLevel.LIGHT, RewriteLevel.MODERATE, RewriteLevel.HEAVY, RewriteLevel.ULTRA]
    built = 0
    for doc in DATASET["documents"]:
        for mode in modes:
            for level in levels:
                sys_p, usr_p = build_rewrite_prompt(doc["text"][:1500], mode, level, preserve_markdown=doc["is_markdown"])
                assert sys_p.strip()
                assert "<original_text>" in usr_p
                built += 1
    assert built == 720


def test_invalid_prompt_inputs_rejected():
    with pytest.raises(ValueError):
        build_messages("", mode="standard", level="light")
    with pytest.raises(ValueError):
        build_humanizer_messages("hello", mode="unknown", level="ultra")
    with pytest.raises(ValueError):
        build_review_messages("source", "", mode="standard", level="light")
    with pytest.raises(ValueError):
        build_editorial_review_messages("source", "", mode="natural", level="ultra")
