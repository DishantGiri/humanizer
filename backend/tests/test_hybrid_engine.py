"""Unit and integration tests for the optional hybrid local NLP + HF paraphrasing engine."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import app
from config import RewriteLevel, RewriteMode
from services.candidate_selector import select_best_candidate
from services.document_reconstructor import reconstruct_document, reconstruct_markdown
from services.editorial_reviewer import EditorialReviewer
from services.factual_validator import validate_facts
from services.grammar_validator import validate_grammar
from services.humarin_engine import HumarinParaphraseEngine
from services.humanizer_engine import HybridHumanizerEngine
from services.model_manager import MODEL_MAX_TOKENS, ModelManager
from services.pegasus_engine import PegasusParaphraseEngine
from services.sentence_segmenter import is_eligible_sentence, segment_document, split_sentences
from services.vamsi_engine import VamsiParaphraseEngine
from writing import WritingSettings


class _FakeTokenizer:
    def __init__(self, tok_len_fn=None):
        self.tok_len_fn = tok_len_fn or (lambda s: len(s.split()))
        self.seen_prompts = []

    def __call__(self, texts, add_special_tokens=True, truncation=False, padding=False, return_tensors=None):
        assert truncation is False, "Tokenizer must never silently truncate user input."
        if isinstance(texts, str):
            return {"input_ids": list(range(self.tok_len_fn(texts)))}
        self.seen_prompts.extend(texts)
        return {"input_ids": [[1] * max(1, self.tok_len_fn(t)) for t in texts]}

    def batch_decode(self, outputs, skip_special_tokens=True):
        return list(outputs)


class _FakeSeq2SeqModel:
    def __init__(self, outputs_fn):
        self.outputs_fn = outputs_fn
        self.eval_called = False
        self.generate_calls = 0

    def eval(self):
        self.eval_called = True
        return self

    def generate(self, **kwargs):
        self.generate_calls += 1
        batch_size = len(kwargs["input_ids"])
        num_return = kwargs.get("num_return_sequences", 1)
        return self.outputs_fn(batch_size, num_return)


def test_model_manager_lazy_load_and_lru_eviction():
    mgr = ModelManager(max_loaded_models=1, max_concurrent_inference=1, device="cpu")
    loads = []

    def make_loader(tag):
        def _load(model_id, device):
            loads.append((tag, model_id, device))
            return (f"tok-{tag}", f"model-{tag}")
        return _load

    assert mgr.get_or_load("pegasus", loader=make_loader("p")) == ("tok-p", "model-p")
    assert mgr.status()["loaded_models"] == ["pegasus"]

    # Cache hit does not reload
    assert mgr.get_or_load("pegasus", loader=make_loader("p2")) == ("tok-p", "model-p")
    assert len(loads) == 1

    # Loading a second model evicts LRU model
    assert mgr.get_or_load("humarin", loader=make_loader("h")) == ("tok-h", "model-h")
    assert mgr.status()["loaded_models"] == ["humarin"]

    mgr.unload_all()
    assert mgr.status()["loaded_models"] == []


def test_sentence_segmenter_and_lossless_reconstruction():
    doc = "  First sentence stays here. Second sentence follows cleanly.\n\nAnother paragraph arrives now."
    seg = segment_document(doc, backend="regex")
    assert len(seg["paragraphs"]) == 2
    assert len(seg["paragraphs"][0]["sentences"]) == 2
    assert reconstruct_document(seg, {}) == doc

    rebuilt = reconstruct_document(
        seg,
        {"First sentence stays here.": "The opening sentence remains here."},
    )
    assert rebuilt.startswith("  The opening sentence remains here. Second sentence follows cleanly.\n\n")
    assert is_eligible_sentence("This is a regular English sentence with enough words.")
    assert not is_eligible_sentence("https://example.com/resource")
    assert not is_eligible_sentence("# Markdown Heading")
    assert not is_eligible_sentence("```python")
    assert not is_eligible_sentence("(Smith et al., 2024)")
    assert len(split_sentences("One short sentence. Another short sentence.", backend="regex")) == 2


def test_pegasus_humarin_vamsi_adapters_respect_token_limits_and_eval():
    mgr = ModelManager(max_loaded_models=2, device="cpu")

    # PEGASUS skips sentences over 60 tokens without truncating
    peg_tok = _FakeTokenizer(tok_len_fn=lambda s: 65 if "OVER_PEG" in s else 12)
    peg_model = _FakeSeq2SeqModel(lambda bs, nr: ["Short rewrite one.", "Short rewrite one."][: bs * nr])
    peg = PegasusParaphraseEngine(mgr)
    peg_res = peg.generate_candidates(
        ["A short English sentence.", "OVER_PEG long sentence here."],
        num_candidates=2,
        loader=lambda _id, _dev: (peg_tok, peg_model),
        require_enabled=False,
    )
    assert peg_model.eval_called
    assert peg_res["oversized"] == ["OVER_PEG long sentence here."]
    assert peg_res["candidates"]["A short English sentence."] == ["Short rewrite one."]

    # Humarin formats with T5 prefix and skips >128 tokens
    hum_tok = _FakeTokenizer(tok_len_fn=lambda s: MODEL_MAX_TOKENS["humarin"] + 5 if "OVER_HUM" in s else 20)
    hum_model = _FakeSeq2SeqModel(lambda bs, nr: ["Fresh phrasing.", "Cleaner rewrite."][: bs * nr])
    hum = HumarinParaphraseEngine(mgr)
    hum_res = hum.generate_candidates(
        ["This sentence needs fresh phrasing.", "OVER_HUM sentence here."],
        num_candidates=2,
        loader=lambda _id, _dev: (hum_tok, hum_model),
        require_enabled=False,
    )
    assert hum_model.eval_called
    assert any(p.startswith("paraphrase: ") and p.endswith(" </s>") for p in hum_tok.seen_prompts)
    assert hum_res["oversized"] == ["OVER_HUM sentence here."]
    assert len(hum_res["candidates"]["This sentence needs fresh phrasing."]) == 2

    # Vamsi formats with T5 prefix and skips >256 tokens
    vam_tok = _FakeTokenizer(tok_len_fn=lambda s: MODEL_MAX_TOKENS["vamsi"] + 10 if "OVER_VAM" in s else 30)
    vam_model = _FakeSeq2SeqModel(lambda bs, nr: ["Reworded version."][: bs * nr])
    vam = VamsiParaphraseEngine(mgr)
    vam_res = vam.generate_candidates(
        ["A clear sentence for Vamsi testing.", "OVER_VAM sentence here."],
        num_candidates=1,
        loader=lambda _id, _dev: (vam_tok, vam_model),
        require_enabled=False,
    )
    assert vam_model.eval_called
    assert any(p.startswith("paraphrase: ") and p.endswith(" </s>") for p in vam_tok.seen_prompts)
    assert vam_res["oversized"] == ["OVER_VAM sentence here."]
    assert vam_res["candidates"]["A clear sentence for Vamsi testing."] == ["Reworded version."]


def test_factual_and_grammar_validators():
    orig = "Nepal recorded 42% growth in 2024 according to https://example.org/report."
    good = "In 2024, Nepal saw 42% growth as reported at https://example.org/report."
    assert validate_facts(orig, good, protected_keywords=["Nepal"])["passed"] is True

    bad_num = "Nepal recorded 50% growth in 2024 according to https://example.org/report."
    assert "changed_numbers" in validate_facts(orig, bad_num)["reasons"]

    bad_url = "Nepal recorded 42% growth in 2024."
    assert "missing_url" in validate_facts(orig, bad_url)["reasons"]

    bad_neg = "The trial did produce strong results."
    assert "negation_shift" in validate_facts("The trial did not produce strong results.", bad_neg)["reasons"]

    bad_kw = "The country recorded 42% growth in 2024 according to https://example.org/report."
    assert "missing_protected_keyword" in validate_facts(orig, bad_kw, protected_keywords=["Nepal"])["reasons"]

    # Grammar checks
    assert validate_grammar(
        "Teams carefully review every draft before final publication today.",
        "Teams review drafts carefully before final publication today.",
    )["passed"] is True
    assert "truncated_sentence" in validate_grammar(
        "Teams carefully review every draft before final publication today.",
        "Teams review.",
    )["reasons"]
    assert "missing_terminal_punctuation" in validate_grammar(
        "Teams review every draft carefully.",
        "Teams review every draft carefully",
    )["reasons"]


def test_candidate_selector_dedup_reject_and_keep_original():
    orig = "The city of Butwal had 120 new shops in 2024."
    cands = [
        {"text": orig, "model": "humarin"},  # unchanged copy
        {"text": "The city of Butwal had 999 new shops in 2024.", "model": "vamsi"},  # wrong number
        {"text": "In 2024, Butwal gained 120 new shops.", "model": "humarin"},  # valid
        {"text": "in 2024, butwal gained 120 new shops.", "model": "vamsi"},  # duplicate
    ]
    res = select_best_candidate(
        orig,
        cands,
        protected_keywords=["Butwal"],
        min_semantic=40.0,
        semantic_fn=lambda a, b: 85.0,
    )
    assert res["changed"] is True
    assert res["selected"] == "In 2024, Butwal gained 120 new shops."
    assert res["selected_model"] == "humarin"
    assert res["duplicate_count"] == 1
    assert res["rejected_count"] == 3
    assert res["rejection_reasons"]["unchanged_copy"] == 1
    assert res["rejection_reasons"]["changed_numbers"] == 1
    assert res["rejection_reasons"]["duplicate"] == 1

    # Falls back to original when no candidate is safe
    bad_only = [
        {"text": "The city had 99 new shops in 2024.", "model": "humarin"},
    ]
    fallback = select_best_candidate(orig, bad_only, semantic_fn=lambda a, b: 90.0)
    assert fallback["changed"] is False
    assert fallback["selected"] == orig
    assert fallback["selected_model"] == "original"


def test_document_reconstructor_preserves_markdown():
    md = "# Overview\n\nFirst sentence here. Second sentence here.\n\n```python\nx = 1\n```"
    out = reconstruct_markdown(md, lambda block: block.replace("First", "Opening"))
    assert "# Overview" in out
    assert "```python\nx = 1\n```" in out
    assert "Opening sentence here." in out


def test_editorial_reviewer_safety_gates():
    orig = "Butwal saw 15% growth in 2024."
    draft = "In 2024, Butwal recorded 15% growth."

    fake_rewriter = MagicMock()
    fake_rewriter.editorial_review.return_value = "Butwal experienced 15% growth during 2024."
    res_ok = EditorialReviewer(rewriter=fake_rewriter).review(orig, draft, mode=RewriteMode.NATURAL, level=RewriteLevel.ULTRA)
    assert res_ok["applied"] is True
    assert res_ok["text"] == "Butwal experienced 15% growth during 2024."

    fake_rewriter.editorial_review.return_value = "Butwal experienced 80% growth during 2024."
    res_bad = EditorialReviewer(rewriter=fake_rewriter).review(orig, draft, mode=RewriteMode.NATURAL, level=RewriteLevel.ULTRA)
    assert res_bad["applied"] is False
    assert res_bad["text"] == draft
    assert "fact_check_failed" in res_bad["reason"]


def test_hybrid_engine_independent_candidates_and_routing():
    mgr = ModelManager(max_loaded_models=2, device="cpu")
    orig = "Modern teams use clear writing to share project updates quickly."

    # Verify independent execution: both models receive the ORIGINAL sentence, never each other's output
    hum_seen = []
    vam_seen = []

    def hum_loader(_id, _dev):
        tok = _FakeTokenizer(lambda s: 10)
        tok.seen_prompts = hum_seen
        model = _FakeSeq2SeqModel(lambda bs, nr: ["Clear writing helps modern teams share project updates quickly."])
        return tok, model

    def vam_loader(_id, _dev):
        tok = _FakeTokenizer(lambda s: 10)
        tok.seen_prompts = vam_seen
        model = _FakeSeq2SeqModel(lambda bs, nr: ["Modern teams share project updates quickly with clear writing."])
        return tok, model

    def peg_loader(_id, _dev):
        tok = _FakeTokenizer(lambda s: 10)
        model = _FakeSeq2SeqModel(lambda bs, nr: [orig])
        return tok, model

    fake_llm = MagicMock()
    fake_llm.process.return_value = "LLM routed rewrite."
    fake_reviewer = MagicMock()
    fake_reviewer.review.return_value = {"text": "Reviewed local output.", "applied": True, "reason": "ok"}

    engine = HybridHumanizerEngine(
        manager=mgr,
        editorial_reviewer=fake_reviewer,
        llm_pipeline=fake_llm,
    )

    local_out = engine.process(
        orig,
        mode=RewriteMode.NATURAL,
        level=RewriteLevel.MODERATE,
        engine_override="local",
        loaders={"pegasus": peg_loader, "humarin": hum_loader, "vamsi": vam_loader},
        require_enabled=False,
    )
    assert any(orig in p for p in hum_seen)
    assert any(orig in p for p in vam_seen)
    assert not any("Clear writing helps" in p for p in vam_seen)
    assert local_out["engine_metadata"]["changed_sentences"] == 1
    assert local_out["engine_metadata"]["candidates_generated"] == 3
    assert local_out["result"] != orig

    # Hybrid + non-English routes cleanly to LLM
    ne_settings = WritingSettings()
    ne_settings._language = "fr"
    ne_out = engine.process(
        "Bonjour le monde, ceci est un texte de test en francais pour le routage.",
        mode=RewriteMode.NATURAL,
        level=RewriteLevel.MODERATE,
        settings=ne_settings,
        engine_override="hybrid",
        require_enabled=False,
    )
    assert ne_out["result"] == "LLM routed rewrite."
    assert ne_out["engine_metadata"]["fallback_reason"] == "non_english_multilingual_path"


def test_system_metrics_reports_local_model_status():
    client = TestClient(app)
    resp = client.get("/api/system/metrics")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "humanizer_engine" in data
    assert "local_models" in data
    assert "loaded_models" in data["local_models"]
    assert "torch_transformers_available" in data["local_models"]
