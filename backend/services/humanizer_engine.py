"""Hybrid local NLP + Hugging Face + LLM humanizer engine orchestrator."""

from __future__ import annotations

import logging
import time
from collections import Counter
from typing import Any, Callable, Dict, List, Optional, Sequence

from config import (
    ENABLE_EDITORIAL_REVIEW,
    ENABLE_LOCAL_MODELS,
    HUMANIZER_ENGINE,
    MAX_CANDIDATES,
    RewriteLevel,
    RewriteMode,
)
from humanize_pipeline import get_standard_pipeline
from services.candidate_selector import select_best_candidate
from services.document_reconstructor import reconstruct_document, reconstruct_markdown
from services.editorial_reviewer import EditorialReviewer
from services.humarin_engine import HumarinParaphraseEngine
from services.linguistic_transformer import generate_research_candidates
from services.model_manager import ModelManager, get_model_manager
from services.pegasus_engine import PegasusParaphraseEngine
from services.sentence_segmenter import segment_document
from services.vamsi_engine import VamsiParaphraseEngine
from writing import WritingSettings

logger = logging.getLogger(__name__)

# Configurable candidate budgets per editing intensity
INTENSITY_CANDIDATE_CAPS: Dict[int, int] = {
    int(RewriteLevel.LIGHT): 2,
    int(RewriteLevel.MODERATE): 3,
    int(RewriteLevel.HEAVY): 5,
    int(RewriteLevel.ULTRA): 5,
}

# Modes that rely on instruction-following style control or author profile matching
_LLM_PREFERRED_MODES = {
    RewriteMode.ACADEMIC,
    RewriteMode.CREATIVE,
    RewriteMode.PERSONAL,
    RewriteMode.ADVANCED,
}


class HybridHumanizerEngine:
    """
    Coordinates:
      - `llm`: existing 7-stage LLM pipeline (default, safest fallback)
      - `local`: independent local HF model candidates + validation only
      - `hybrid`: independent local HF candidates + validation + optional LLM editorial review
                  (and automatic LLM routing for non-English, oversized, or mode-critical texts)
    """

    def __init__(
        self,
        manager: Optional[ModelManager] = None,
        pegasus: Optional[PegasusParaphraseEngine] = None,
        humarin: Optional[HumarinParaphraseEngine] = None,
        vamsi: Optional[VamsiParaphraseEngine] = None,
        editorial_reviewer: Optional[EditorialReviewer] = None,
        llm_pipeline: Any = None,
    ):
        self.manager = manager or get_model_manager()
        self.pegasus = pegasus or PegasusParaphraseEngine(self.manager)
        self.humarin = humarin or HumarinParaphraseEngine(self.manager)
        self.vamsi = vamsi or VamsiParaphraseEngine(self.manager)
        self.editorial_reviewer = editorial_reviewer or EditorialReviewer()
        self.llm_pipeline = llm_pipeline

    def _get_llm_pipeline(self):
        return self.llm_pipeline or get_standard_pipeline()

    def _enabled_adapters(self) -> List[Any]:
        return [a for a in (self.pegasus, self.humarin, self.vamsi) if a.is_enabled()]

    def _run_llm_fallback(
        self,
        text: str,
        mode: RewriteMode,
        level: RewriteLevel,
        preserve_markdown: bool,
        settings: Optional[WritingSettings],
        notes: Optional[List[str]],
        job_id: Optional[str],
        on_progress: Optional[Callable[[int, str], None]],
        reason: str,
        start_time: float,
    ) -> Dict[str, Any]:
        pipeline = self._get_llm_pipeline()
        kwargs: Dict[str, Any] = {
            "mode": mode,
            "level": level,
            "target_lang": "en",
            "preserve_markdown": preserve_markdown,
            "settings": settings,
            "notes": notes,
        }
        if job_id is not None:
            kwargs["job_id"] = job_id
        if on_progress is not None:
            kwargs["on_progress"] = on_progress
        output = pipeline.process(text, **kwargs)
        return {
            "result": output,
            "engine_metadata": {
                "humanizer_engine": "llm",
                "models_attempted": [],
                "models_used": ["llm_pipeline"],
                "candidates_generated": 0,
                "candidates_rejected": 0,
                "rejection_reasons": {},
                "changed_sentences": None,
                "unchanged_sentences": None,
                "oversized_sentences": 0,
                "editorial_review_applied": False,
                "fallback_reason": reason,
                "segmentation_backend": "none",
                "processing_time_ms": int((time.monotonic() - start_time) * 1000),
            },
        }

    def process(
        self,
        text: str,
        mode: RewriteMode = RewriteMode.STANDARD,
        level: RewriteLevel = RewriteLevel.MODERATE,
        preserve_markdown: bool = False,
        settings: Optional[WritingSettings] = None,
        notes: Optional[List[str]] = None,
        job_id: Optional[str] = None,
        on_progress: Optional[Callable[[int, str], None]] = None,
        engine_override: Optional[str] = None,
        loaders: Optional[Dict[str, Any]] = None,
        require_enabled: bool = True,
    ) -> Dict[str, Any]:
        start_time = time.monotonic()
        mode, level = RewriteMode(mode), RewriteLevel(level)
        engine = (engine_override or HUMANIZER_ENGINE or "llm").strip().lower()
        if engine not in ("llm", "local", "hybrid"):
            engine = "llm"

        settings = settings or WritingSettings()
        protected_keywords: Sequence[str] = list(settings.keywords or [])
        format_override = bool(settings.short_essay or settings.social_post)
        is_english = settings._language in ("en", "und") and (
            not settings.language or settings.language.lower().startswith(("en", "english"))
        )

        # Direct LLM route
        if engine == "llm" or (require_enabled and not ENABLE_LOCAL_MODELS):
            return self._run_llm_fallback(
                text, mode, level, preserve_markdown, settings, notes, job_id, on_progress,
                reason="configured_llm" if engine == "llm" else "local_models_disabled",
                start_time=start_time,
            )

        # Route non-English, format-override, or mode-critical requests to instruction-following LLM
        if engine == "hybrid" and (not is_english or format_override or mode in _LLM_PREFERRED_MODES):
            reason = (
                "non_english_multilingual_path" if not is_english
                else ("format_override_requires_llm" if format_override else "mode_requires_llm")
            )
            return self._run_llm_fallback(
                text, mode, level, preserve_markdown, settings, notes, job_id, on_progress,
                reason=reason, start_time=start_time,
            )

        adapters = self._enabled_adapters() if require_enabled else [self.pegasus, self.humarin, self.vamsi]
        if not adapters:
            if engine == "hybrid":
                return self._run_llm_fallback(
                    text, mode, level, preserve_markdown, settings, notes, job_id, on_progress,
                    reason="no_local_models_enabled", start_time=start_time,
                )
            return {
                "result": text,
                "engine_metadata": {
                    "humanizer_engine": "local",
                    "models_attempted": [],
                    "models_used": [],
                    "candidates_generated": 0,
                    "candidates_rejected": 0,
                    "rejection_reasons": {},
                    "changed_sentences": 0,
                    "unchanged_sentences": 0,
                    "oversized_sentences": 0,
                    "editorial_review_applied": False,
                    "fallback_reason": "no_local_models_enabled",
                    "segmentation_backend": "none",
                    "processing_time_ms": int((time.monotonic() - start_time) * 1000),
                },
            }

        cap = min(MAX_CANDIDATES, INTENSITY_CANDIDATE_CAPS.get(int(level), 3))
        per_model_candidates = max(1, (cap + len(adapters) - 1) // len(adapters))

        models_attempted: List[str] = [a.model_key for a in adapters]
        models_used: set[str] = set()
        total_generated = 0
        total_rejected = 0
        total_rejection_reasons: Counter[str] = Counter()
        total_changed = 0
        total_unchanged = 0
        oversized_all: set[str] = set()
        seg_backend = "regex"

        def _process_prose_block(block: str) -> str:
            nonlocal total_generated, total_rejected, total_changed, total_unchanged, seg_backend
            segmented = segment_document(block)
            seg_backend = segmented["backend"]

            eligible_sents: List[str] = []
            seen_sents: set[str] = set()
            for para in segmented["paragraphs"]:
                for entry in para["sentences"]:
                    s = entry["text"]
                    if entry["eligible"] and s not in seen_sents:
                        seen_sents.add(s)
                        eligible_sents.append(s)

            if not eligible_sents:
                return block

            # Generate candidates INDEPENDENTLY per model (never chained sequentially!)
            pooled_candidates: Dict[str, List[Dict[str, str]]] = {s: [] for s in eligible_sents}
            model_oversized_counts: Counter[str] = Counter()
            any_model_available = False

            # Include offline research-technique candidates (synonym, word-form, voice, word-order)
            for s in eligible_sents:
                rcands = generate_research_candidates(s)
                if rcands:
                    pooled_candidates[s].extend(rcands)
                    any_model_available = True

            for adapter in adapters:
                loader = loaders.get(adapter.model_key) if loaders else None
                gen = adapter.generate_candidates(
                    eligible_sents,
                    num_candidates=per_model_candidates,
                    loader=loader,
                    require_enabled=require_enabled,
                )
                if gen["available"]:
                    any_model_available = True
                for ov in gen.get("oversized", []):
                    model_oversized_counts[ov] += 1
                for orig_s, cand_list in gen.get("candidates", {}).items():
                    for c in cand_list:
                        pooled_candidates[orig_s].append({"text": c, "model": adapter.model_key})

            # Sentences oversized for EVERY attempted model are never truncated
            for s, cnt in model_oversized_counts.items():
                if cnt >= len(adapters) or not pooled_candidates.get(s):
                    oversized_all.add(s)

            if not any_model_available:
                total_unchanged += len(eligible_sents)
                return block

            replacements: Dict[str, str] = {}
            min_sem = {1: 68.0, 2: 60.0, 3: 52.0, 4: 45.0}.get(int(level), 55.0)
            for s in eligible_sents:
                sel = select_best_candidate(
                    s,
                    pooled_candidates.get(s, []),
                    protected_keywords=protected_keywords,
                    min_semantic=min_sem,
                )
                total_generated += sel["generated_count"]
                total_rejected += sel["rejected_count"]
                total_rejection_reasons.update(sel["rejection_reasons"])
                if sel["changed"]:
                    replacements[s] = sel["selected"]
                    models_used.add(sel["selected_model"])
                    total_changed += 1
                else:
                    total_unchanged += 1

            return reconstruct_document(segmented, replacements)

        if preserve_markdown:
            rebuilt = reconstruct_markdown(text, _process_prose_block)
        else:
            rebuilt = _process_prose_block(text)

        fallback_reason = "none"
        editorial_applied = False

        # If no local models loaded or produced any change in hybrid mode, fall back cleanly to LLM
        if not models_used and engine == "hybrid":
            return self._run_llm_fallback(
                text, mode, level, preserve_markdown, settings, notes, job_id, on_progress,
                reason="local_models_unavailable_or_no_safe_candidate", start_time=start_time,
            )

        if not models_used:
            fallback_reason = "local_models_unavailable_or_no_safe_candidate"

        # Optional LLM editorial review in hybrid mode (recommended for Advanced/Ultra)
        should_review = (
            engine == "hybrid"
            and ENABLE_EDITORIAL_REVIEW
            and int(level) >= int(RewriteLevel.HEAVY)
            and bool(models_used)
        )
        if should_review:
            if on_progress:
                on_progress(6, "Running editorial quality review")
            review_res = self.editorial_reviewer.review(
                original=text,
                candidate=rebuilt,
                mode=mode,
                level=level,
                protected_keywords=protected_keywords,
            )
            rebuilt = review_res["text"]
            editorial_applied = review_res["applied"]
            if editorial_applied:
                models_used.add("llm_editorial_review")

        return {
            "result": rebuilt,
            "engine_metadata": {
                "humanizer_engine": engine,
                "models_attempted": models_attempted,
                "models_used": sorted(models_used),
                "candidates_generated": total_generated,
                "candidates_rejected": total_rejected,
                "rejection_reasons": dict(total_rejection_reasons),
                "changed_sentences": total_changed,
                "unchanged_sentences": total_unchanged,
                "oversized_sentences": len(oversized_all),
                "editorial_review_applied": editorial_applied,
                "fallback_reason": fallback_reason,
                "segmentation_backend": seg_backend,
                "processing_time_ms": int((time.monotonic() - start_time) * 1000),
            },
        }
