"""Tests for the four research-based paraphrasing techniques (Thohir et al., 2024)."""

from __future__ import annotations

from config import RewriteLevel, RewriteMode
from prompts import (
    PARAPHRASING_TECHNIQUES,
    RESEARCH_PARAPHRASING_PROMPT,
    build_rewrite_prompt,
)
from services.candidate_selector import select_best_candidate
from services.linguistic_transformer import generate_research_candidates


def test_research_prompt_exports_and_wiring():
    assert "CONTEXTUAL SYNONYM TRANSFORMATION" in RESEARCH_PARAPHRASING_PROMPT
    assert "MORPHOLOGICAL TRANSFORMATION" in RESEARCH_PARAPHRASING_PROMPT
    assert "SYNTACTIC TRANSFORMATION" in RESEARCH_PARAPHRASING_PROMPT
    assert "WORD ORDER TRANSFORMATION" in RESEARCH_PARAPHRASING_PROMPT
    assert set(PARAPHRASING_TECHNIQUES) == {"synonym", "word_form", "voice", "word_order"}

    sys_para, _ = build_rewrite_prompt(
        "Technology has significantly improved communication.",
        RewriteMode.PARAPHRASE,
        RewriteLevel.MODERATE,
    )
    assert RESEARCH_PARAPHRASING_PROMPT in sys_para

    sys_nat, _ = build_rewrite_prompt(
        "Technology has significantly improved communication.",
        RewriteMode.NATURAL,
        RewriteLevel.ULTRA,
    )
    assert "Contextual synonym replacement" in sys_nat
    assert "Word-form changes" in sys_nat


def test_all_four_techniques_on_paper_examples():
    # Technique 1 — Contextual synonym replacement
    c1 = generate_research_candidates("Technology has significantly improved communication.")
    assert any(
        c["model"] == "research_synonym" and "considerably enhanced" in c["text"]
        for c in c1
    )

    # Technique 2 — Changing word forms (morphological)
    c2 = generate_research_candidates("Researchers conducted an analysis of the collected data.")
    assert any(
        c["model"] == "research_word_form" and c["text"] == "Researchers analyzed the collected data."
        for c in c2
    )

    # Technique 3 — Active <-> passive voice transformation
    c3 = generate_research_candidates("Scientists developed a new method for detecting diseases.")
    assert any(
        c["model"] == "research_voice"
        and c["text"] == "A new method for detecting diseases was developed by scientists."
        for c in c3
    )
    c3_rev = generate_research_candidates("A new method for detecting diseases was developed by scientists.")
    assert any(
        c["model"] == "research_voice"
        and c["text"] == "Scientists developed a new method for detecting diseases."
        for c in c3_rev
    )

    # Technique 4 — Changing word order (clause fronting)
    c4 = generate_research_candidates("Students can improve their writing skills through regular practice.")
    assert any(
        c["model"] == "research_word_order"
        and c["text"] == "Through regular practice, students can improve their writing skills."
        for c in c4
    )


def test_research_candidates_pass_factual_selector():
    orig = "Researchers conducted an analysis of the collected data in 2024."
    cands = generate_research_candidates(orig)
    assert cands
    sel = select_best_candidate(orig, cands, min_semantic=40.0, semantic_fn=lambda a, b: 92.0)
    assert sel["changed"] is True
    assert "2024" in sel["selected"]
    assert sel["selected_model"] in {"research_synonym", "research_word_form", "research_voice", "research_word_order"}
