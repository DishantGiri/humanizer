"""
API routes for the rewrite pipeline, linguistic/quality analysis, streaming progress,
background jobs, and individual sentence alternatives.
"""

import hashlib
import io
import json
import logging
import queue
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, HTTPException, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator

from ai_checker import AICheckEngine
from analyzer import analyze
from cache_limiter import get_cached_rewrite, is_rate_limited, set_cached_rewrite
from config import (
    ENABLE_LOCAL_MODELS,
    GEMINI_MODEL,
    GROQ_MODEL,
    HUMANIZER_ENGINE,
    MAX_INPUT_LENGTH,
    MIN_INPUT_WORDS,
    OPENROUTER_MODEL,
    RewriteLevel,
    RewriteMode,
)
from db import execute_query, fetch_all, fetch_one
from humanize_pipeline import get_standard_pipeline
from markdown_handler import has_markdown_syntax
from nlp_analyzer import analyze_text_nlp
from prompts.cloakwriter_prompts import matches_short_essay
from rewriter import TextRewriter, generation_budget, get_token_usage
from rewrite_quality import consistency_issue
from routes.auth import UserResponse, get_current_user_from_token, get_optional_user_from_token
from routes.profiles import saved_profile
from services.document_processor import (
    JobCancelledError,
    cancel_job,
    create_job,
    get_job,
    get_memory_snapshot,
    update_job,
)
from services.detector_checker import run_detector_checks
from services.dictionary_service import dictionary_capabilities, lookup_word
from services.document_restructurer import RestructureRequest, restructure_document
from services.humanizer_engine import HybridHumanizerEngine
from services.quality_evaluator import evaluate_document_quality
from services.report_generator import export_analysis_csv, export_analysis_json
from services.sentence_humanizer import (
    SentenceHumanizeRequest,
    analyze_human_signals,
    fix_flagged_sentences,
    humanize_sentence_by_sentence,
)
from services.model_manager import get_model_manager
from services.quality_analyzer import build_quality_analysis
from services.readability_analyzer import count_prose_words
from utils import compute_reading_time, compute_word_diff, count_changes, sanitize_input
from writing import WritingSettings, detect_language, keyword_count, profile_comparison

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["rewrite"])

_INTENSITY_NAME_TO_LEVEL: dict[str, RewriteLevel] = {
    "light": RewriteLevel.LIGHT,
    "1": RewriteLevel.LIGHT,
    "moderate": RewriteLevel.MODERATE,
    "balanced": RewriteLevel.MODERATE,
    "medium": RewriteLevel.MODERATE,
    "2": RewriteLevel.MODERATE,
    "heavy": RewriteLevel.HEAVY,
    "strong": RewriteLevel.HEAVY,
    "advanced": RewriteLevel.HEAVY,
    "3": RewriteLevel.HEAVY,
    "ultra": RewriteLevel.ULTRA,
    "4": RewriteLevel.ULTRA,
}

_LEVEL_TO_INTENSITY_NAME: dict[int, str] = {
    1: "light",
    2: "moderate",
    3: "heavy",
    4: "ultra",
}


# ── Models ──────────────────────────────────────────────────────────────────

class RewriteRequest(WritingSettings):
    text: str = Field(..., min_length=1, description="The text to rewrite")
    mode: RewriteMode = Field(default=RewriteMode.NATURAL, description="Rewrite style mode")
    level: RewriteLevel = Field(default=RewriteLevel.HEAVY, description="Rewrite intensity level (1-4)")
    intensity: Optional[str] = Field(default=None, description="Optional intensity alias (light, moderate, heavy, ultra)")
    preserve_markdown: Optional[bool] = Field(
        default=None,
        description="Preserve Markdown structure and keep headings/tables verbatim. Auto-detected if omitted.",
    )
    request_id: Optional[str] = Field(default=None, description="Optional client request ID for cancellation")

    @model_validator(mode="before")
    @classmethod
    def _normalize_mode_and_intensity(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        updated = dict(data)
        if isinstance(updated.get("mode"), str):
            updated["mode"] = updated["mode"].strip().lower()
        raw_intensity = updated.get("intensity")
        if raw_intensity is not None and "level" not in updated:
            mapped = _INTENSITY_NAME_TO_LEVEL.get(str(raw_intensity).strip().lower())
            if mapped is not None:
                updated["level"] = mapped
        elif isinstance(updated.get("level"), str):
            mapped = _INTENSITY_NAME_TO_LEVEL.get(updated["level"].strip().lower())
            if mapped is not None:
                updated["level"] = mapped
        return updated


class AnalyzeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_INPUT_LENGTH, description="The text to analyze")


class AnalyzePairRequest(BaseModel):
    original_text: str = Field(..., min_length=1, max_length=MAX_INPUT_LENGTH)
    rewritten_text: str = Field(..., min_length=1, max_length=MAX_INPUT_LENGTH)
    mode: RewriteMode = Field(default=RewriteMode.STANDARD)
    level: RewriteLevel = Field(default=RewriteLevel.MODERATE)
    preserve_markdown: Optional[bool] = None


class SentenceRewriteRequest(BaseModel):
    sentence: str = Field(..., min_length=2, max_length=2000)
    context: str = Field(default="", max_length=4000)
    mode: RewriteMode = Field(default=RewriteMode.STANDARD)
    level: RewriteLevel = Field(default=RewriteLevel.MODERATE)
    count: int = Field(default=3, ge=1, le=5)
    keywords: list[str] = Field(default_factory=list, max_length=20)


class AICheckRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_INPUT_LENGTH, description="The text to analyze for AI forensic signals")


class DeepAnalysisRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_INPUT_LENGTH)
    original_text: Optional[str] = Field(default=None, max_length=MAX_INPUT_LENGTH)
    is_markdown: Optional[bool] = None
    include_external_detectors: bool = Field(default=False)
    format: str = Field(default="json")


class DetectorCheckRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_INPUT_LENGTH)
    include_external: bool = Field(default=True)


class DetectorRetryRequest(BaseModel):
    original_text: str = Field(..., min_length=1, max_length=MAX_INPUT_LENGTH)
    current_text: str = Field(..., min_length=1, max_length=MAX_INPUT_LENGTH)
    mode: RewriteMode = Field(default=RewriteMode.NATURAL)
    level: RewriteLevel = Field(default=RewriteLevel.ULTRA)
    max_attempts: int = Field(default=2, ge=1, le=2)
    include_external: bool = Field(default=True)
    preserve_markdown: Optional[bool] = None
    keywords: list[str] = Field(default_factory=list, max_length=20)


class StatsResponse(BaseModel):
    word_count: int
    character_count: int
    sentence_count: int
    paragraph_count: int
    avg_sentence_length: float
    readability_score: float
    readability_grade: str
    vocabulary_diversity: float
    repeated_words: list[dict]
    repeated_phrases: list[dict]
    passive_voice_count: int
    reading_time_seconds: int


class FileParseResponse(BaseModel):
    filename: str
    text: str
    word_count: int
    character_count: int


class AnalysisEnvelope(BaseModel):
    before: dict
    after: dict
    semantic_similarity: Optional[float] = None
    paraphrasing_depth: Optional[float] = None
    factual_preservation: Optional[float] = None
    content_type: Optional[str] = None
    changed_sentences: Optional[int] = None
    preserved_entities: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class RewriteResponse(BaseModel):
    document_id: str
    original_text: str
    rewritten_text: str
    mode: str
    intensity: str
    analysis: AnalysisEnvelope
    rewritten: str
    original_stats: dict
    rewritten_stats: dict
    changes: dict
    reading_time: dict
    meaning_preserved: bool
    meaning_reason: str
    editing_note: str = ""
    detected_language: str = "und"
    style_comparison: dict | None = None
    keyword_counts: list[dict] = Field(default_factory=list)
    meaning_preservation_score: float = 95.0
    similarity_metrics: Optional[dict] = None
    nlp_analysis: Optional[dict] = None
    ai_check: Optional[dict] = None
    detector_checks: Optional[dict] = None
    word_diff: list[dict]
    sentence_changes: list[dict] = Field(default_factory=list)
    paragraph_changes: list[dict] = Field(default_factory=list)
    token_usage: Optional[dict] = None
    engine_metadata: Optional[dict] = None
    is_markdown: bool = False
    output_format: str = "original"
    short_essay_valid: Optional[bool] = None


# ── Helpers ─────────────────────────────────────────────────────────────────

def _extract_document_title(text: str) -> tuple[Optional[str], str]:
    if not text:
        return None, text
    lines = [l.strip() for l in text.strip().split("\n") if l.strip()]
    if not lines:
        return None, text
    first_line = lines[0]
    words = first_line.split()
    is_title = False
    if first_line.startswith(("#", "Title:", "TITLE:", "Heading:", "HEADING:")):
        is_title = True
    elif len(words) <= 12 and not any(punct in first_line for punct in (".", "!", "?", ";", ":")):
        is_title = True

    if is_title and len(lines) > 1:
        title = first_line
        body_start_idx = text.find(first_line) + len(first_line)
        body_text = text[body_start_idx:].strip()
        return title, body_text
    return None, text


def _prepare_rewrite_context(request: RewriteRequest, user: Optional[UserResponse]):
    user_id_str = user.id if user else "anonymous"

    if is_rate_limited(user_id_str, limit=30, window_seconds=60):
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded. Please wait a minute before making more rewrite requests.",
        )

    plan_limits = {
        "free": {"max_words": 400, "max_usage": 10},
        "starter": {"max_words": 1000, "max_usage": 30},
        "plus": {"max_words": 1000, "max_usage": 30},
        "pro": {"max_words": 2500, "max_usage": 80},
        "enterprise": {"max_words": 5000, "max_usage": 250},
    }

    user_plan = user.plan if (user and hasattr(user, "plan") and user.plan) else "free"
    cfg = plan_limits.get(user_plan, plan_limits["free"])

    daily_usage_count = 0
    if user:
        today_start = datetime.now(timezone.utc).strftime("%Y-%m-%d 00:00:00")
        daily_usage_row = fetch_one(
            "SELECT COUNT(*) as cnt FROM history WHERE user_id = ? AND created_at >= ?",
            (user.id, today_start),
        )
        daily_usage_count = (
            daily_usage_row["cnt"] if (daily_usage_row and "cnt" in daily_usage_row) else user.usage_count
        )

    if user and daily_usage_count >= cfg["max_usage"]:
        raise HTTPException(
            status_code=403,
            detail=f"{user_plan.capitalize()} plan limit reached ({cfg['max_usage']} humanizations per day used). Please upgrade your plan to continue or try again tomorrow.",
        )

    is_markdown = (
        request.preserve_markdown
        if request.preserve_markdown is not None
        else has_markdown_syntax(request.text)
    )

    input_word_count = count_prose_words(request.text, is_markdown=is_markdown)
    if input_word_count < MIN_INPUT_WORDS:
        raise HTTPException(
            status_code=400,
            detail=f"Text must be at least {MIN_INPUT_WORDS} words.",
        )
    if input_word_count > cfg["max_words"]:
        raise HTTPException(
            status_code=400,
            detail=f"Your {user_plan.capitalize()} plan allows up to {cfg['max_words']} words per input. This text has {input_word_count} words. Please upgrade to a higher plan for larger word limits.",
        )

    if len(request.text) > MAX_INPUT_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=f"Input text exceeds maximum absolute length of {MAX_INPUT_LENGTH} characters.",
        )

    if is_markdown:
        clean_text = request.text.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not clean_text:
            raise HTTPException(status_code=400, detail="Input text is empty after sanitization.")
        doc_title, text_body = None, clean_text
    else:
        clean_text = sanitize_input(request.text.replace("\r\n", "\n").replace("\r", "\n"))
        if not clean_text:
            raise HTTPException(status_code=400, detail="Input text is empty after sanitization.")
        doc_title, text_body = _extract_document_title(clean_text)

    settings = WritingSettings.model_validate(request.model_dump(include=set(WritingSettings.model_fields)))
    if settings.short_essay or settings.social_post:
        doc_title, text_body = None, clean_text
    settings._language = detect_language(clean_text)
    if request.mode == RewriteMode.PERSONAL:
        if settings.use_profile:
            if not user:
                raise HTTPException(401, "Sign in to use your writing profile.")
            settings._profile = saved_profile(user.id)
            if not settings._profile:
                raise HTTPException(422, "Save your writing profile first.")
        elif not settings.writing_samples:
            raise HTTPException(422, "Add a writing sample or choose your saved profile.")
    elif settings.writing_samples or settings.use_profile:
        raise HTTPException(422, "Choose Write Like Me to use a personal profile.")

    if any(not keyword_count(clean_text, word) for word in settings.keywords):
        raise HTTPException(422, "Each protected keyword must appear in the original with the same capitalization.")

    return is_markdown, clean_text, doc_title, text_body, settings


def _execute_rewrite_pipeline(
    request: RewriteRequest,
    user: Optional[UserResponse],
    on_progress=None,
    job_id: Optional[str] = None,
) -> RewriteResponse:
    is_markdown, clean_text, doc_title, text_body, settings = _prepare_rewrite_context(request, user)
    document_id = job_id or request.request_id or str(uuid.uuid4())
    custom = bool(settings.model_dump(exclude_defaults=True))
    notes: list[str] = []
    level_val = int(request.level)
    from prompts import build_rewrite_prompt as _build_sys_prompt
    _sys_for_hash, _ = _build_sys_prompt("cache_key_probe", request.mode, request.level, preserve_markdown=is_markdown, settings=settings)
    _model_sig = f"{GROQ_MODEL}|{OPENROUTER_MODEL}|{GEMINI_MODEL}"
    prompt_digest = hashlib.sha256(f"{_sys_for_hash}\0{_model_sig}".encode("utf-8")).hexdigest()[:8]
    active_engine = (HUMANIZER_ENGINE or "llm").strip().lower()
    use_hybrid = active_engine in ("hybrid", "local") and ENABLE_LOCAL_MODELS
    engine_tag = f":{active_engine}" if use_hybrid else ""
    cache_mode = f"voice-v7:{prompt_digest}{engine_tag}:{request.mode.value}:lvl{level_val}:fmt{settings.output_format}" + (":md" if is_markdown else "")

    cached_output = None if custom else get_cached_rewrite(clean_text, cache_mode, level_val)
    token_usage: Optional[dict] = None
    engine_metadata: Optional[dict] = None
    if cached_output:
        logger.info("Serving rewrite from cache.")
        rewritten = cached_output
        if on_progress:
            on_progress(7, "Loaded cached completion")
    else:
        try:
            target_text = text_body if doc_title else clean_text

            chain_kwargs: dict[str, Any] = {
                "mode": request.mode,
                "level": request.level,
                "preserve_markdown": is_markdown,
                "settings": settings,
                "notes": notes,
            }
            if job_id or request.request_id:
                chain_kwargs["job_id"] = job_id or request.request_id
            if on_progress is not None:
                chain_kwargs["on_progress"] = on_progress

            if use_hybrid:
                hybrid_res = HybridHumanizerEngine().process(target_text, **chain_kwargs)
                rewritten = hybrid_res["result"]
                engine_metadata = hybrid_res.get("engine_metadata")
            else:
                pipeline = get_standard_pipeline()
                chain_kwargs["target_lang"] = "en"
                rewritten = pipeline.process(target_text, **chain_kwargs)
                engine_metadata = {
                    "humanizer_engine": "llm",
                    "models_used": ["llm_pipeline"],
                }
            token_usage = get_token_usage()

            if doc_title:
                rewritten = f"{doc_title}\n\n{rewritten}"

            if settings.changed_keyword(clean_text, rewritten):
                rewritten = clean_text
                notes.append("The original was kept because a protected keyword changed.")
        except JobCancelledError:
            raise HTTPException(status_code=499, detail="Request cancelled.")
        except Exception as e:
            logger.error("Rewrite error (%s)", type(e).__name__)
            raise HTTPException(
                status_code=500,
                detail="Text humanization service is temporarily busy. Please try again in a few seconds.",
            )

    format_override = bool(settings.short_essay or settings.social_post)
    allow_reorder = level_val >= RewriteLevel.HEAVY or request.mode == RewriteMode.ADVANCED or format_override
    issue = consistency_issue(clean_text, rewritten, allow_reorder=allow_reorder, format_override=format_override)
    if issue:
        rewritten = clean_text
        notes.append("The draft failed a consistency check. The original text is shown.")
    changed = rewritten.split() != clean_text.split()
    if not changed:
        notes.append("No wording changed. This request did not count toward your daily limit.")

    # Authoritative analysis strictly on the actual completed rewritten text
    qa = build_quality_analysis(
        clean_text,
        rewritten,
        mode=request.mode,
        level=request.level,
        is_markdown=is_markdown,
        english=(settings._language == "en"),
        extra_warnings=[issue] if issue else None,
    )
    sim_metrics = qa["similarity_metrics"]
    nlp_data = analyze_text_nlp(rewritten)

    meaning_preserved = issue is None and qa["meaning_preserved"]
    depth_pct = float(qa.get("paraphrasing_depth") or 0.0)
    meaning_reason = issue or (
        "Local consistency and text similarity checks passed. Review important facts."
        if meaning_preserved
        else "Low text similarity or missing entities. Compare the rewrite with the original."
    )

    original_stats = qa["before"]
    rewritten_stats = qa["after"]
    changes = count_changes(clean_text, rewritten)
    reading_time = compute_reading_time(rewritten)
    word_diff = compute_word_diff(clean_text, rewritten)
    ai_check_data = qa["ai_check"]
    detector_checks_data = run_detector_checks(rewritten, include_external=False)

    meaningful_change = changed and depth_pct >= 5.0
    if changed and not meaningful_change:
        notes.append("Minimal wording changed (< 5% depth). This request did not count toward your daily limit.")

    if meaningful_change and meaning_preserved and not (cached_output or custom or notes):
        set_cached_rewrite(clean_text, cache_mode, level_val, rewritten)

    if user and meaningful_change:
        q_inc = "UPDATE users SET usage_count = usage_count + 1 WHERE id = ?"
        execute_query(q_inc, (user.id,))

        hist_id = str(uuid.uuid4())
        word_cnt = rewritten_stats["word_count"]
        created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        q_hist = """
            INSERT INTO history (id, user_id, original_text, rewritten_text, mode, level, word_count, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        execute_query(
            q_hist,
            (hist_id, user.id, clean_text, rewritten, request.mode.value, level_val, word_cnt, created_at),
        )

    author = settings.author_profile()
    intensity_label = _LEVEL_TO_INTENSITY_NAME.get(level_val, "moderate")
    analysis_envelope = AnalysisEnvelope(
        before=original_stats,
        after=rewritten_stats,
        semantic_similarity=qa["semantic_similarity"],
        paraphrasing_depth=qa["paraphrasing_depth"],
        factual_preservation=qa["factual_preservation"],
        content_type=qa["content_type"],
        changed_sentences=qa["changed_sentences"],
        preserved_entities=qa["preserved_entities"],
        warnings=qa["warnings"],
    )

    return RewriteResponse(
        document_id=document_id,
        original_text=clean_text,
        rewritten_text=rewritten,
        mode=request.mode.value,
        intensity=intensity_label,
        analysis=analysis_envelope,
        rewritten=rewritten,
        original_stats=original_stats,
        rewritten_stats=rewritten_stats,
        changes=changes,
        reading_time=reading_time,
        meaning_preserved=meaning_preserved,
        meaning_reason=meaning_reason,
        editing_note=" ".join(dict.fromkeys(n.strip() for n in notes if n and n.strip())),
        detected_language=settings._language,
        style_comparison=profile_comparison(author, rewritten, settings._language) if author else None,
        keyword_counts=[
            {"keyword": k, "before": keyword_count(clean_text, k), "after": keyword_count(rewritten, k)}
            for k in settings.keywords
        ],
        meaning_preservation_score=sim_metrics.get("meaning_preservation_score", 95.0),
        similarity_metrics=sim_metrics,
        nlp_analysis=nlp_data,
        ai_check=ai_check_data,
        detector_checks=detector_checks_data,
        word_diff=word_diff,
        sentence_changes=qa["sentence_changes"],
        paragraph_changes=qa["paragraph_changes"],
        token_usage=token_usage,
        engine_metadata=engine_metadata,
        is_markdown=is_markdown or settings.short_essay,
        output_format=settings.output_format,
        short_essay_valid=matches_short_essay(rewritten) if settings.short_essay else None,
    )


# ── Endpoints ───────────────────────────────────────────────────────────────

@router.post("/analyze")
def analyze_text(request: AnalyzeRequest):
    if not request.text.strip():
        raise HTTPException(422, "Enter some text to analyze.")
    return {**analyze(request.text).to_dict(), "detected_language": detect_language(request.text)}


@router.post("/analyze-pair")
def analyze_pair(request: AnalyzePairRequest):
    """Recompute synchronized before/after analysis when the user edits or accepts/rejects changes."""
    is_md = (
        request.preserve_markdown
        if request.preserve_markdown is not None
        else has_markdown_syntax(request.original_text)
    )
    lang = detect_language(request.original_text)
    qa = build_quality_analysis(
        request.original_text,
        request.rewritten_text,
        mode=request.mode,
        level=request.level,
        is_markdown=is_md,
        english=(lang == "en"),
    )
    return {
        "analysis": {
            "before": qa["before"],
            "after": qa["after"],
            "semantic_similarity": qa["semantic_similarity"],
            "paraphrasing_depth": qa["paraphrasing_depth"],
            "factual_preservation": qa["factual_preservation"],
            "content_type": qa["content_type"],
            "changed_sentences": qa["changed_sentences"],
            "preserved_entities": qa["preserved_entities"],
            "warnings": qa["warnings"],
        },
        "original_stats": qa["before"],
        "rewritten_stats": qa["after"],
        "changes": count_changes(request.original_text, request.rewritten_text),
        "reading_time": compute_reading_time(request.rewritten_text),
        "word_diff": compute_word_diff(request.original_text, request.rewritten_text),
        "similarity_metrics": qa["similarity_metrics"],
        "ai_check": qa["ai_check"],
        "sentence_changes": qa["sentence_changes"],
        "paragraph_changes": qa["paragraph_changes"],
        "meaning_preserved": qa["meaning_preserved"],
    }


@router.post("/ai-check")
async def run_ai_check(request: AICheckRequest):
    """Forensic AI detection endpoint implementing Signals A through I (0 to 27 points)."""
    if not request.text.strip():
        raise HTTPException(422, "Enter some text to analyze.")
    report = AICheckEngine.analyze(request.text)
    return report.to_dict()


@router.post("/analysis/deep")
def deep_analysis(request: DeepAnalysisRequest, response: Response):
    """Run 4-stage Macro, Sentence, Micro, and Final Assessment analysis."""
    if not request.text.strip():
        raise HTTPException(422, "Enter some text to analyze.")
    response.headers["Cache-Control"] = "no-store"
    is_md = request.is_markdown if request.is_markdown is not None else has_markdown_syntax(request.text)
    return evaluate_document_quality(
        request.text,
        original_text=request.original_text,
        is_markdown=is_md,
        include_external_detectors=request.include_external_detectors,
    )


@router.post("/analysis/export")
def export_deep_analysis(request: DeepAnalysisRequest):
    """Export 4-stage analysis report as JSON or CSV."""
    if not request.text.strip():
        raise HTTPException(422, "Enter some text to export.")
    is_md = request.is_markdown if request.is_markdown is not None else has_markdown_syntax(request.text)
    report = evaluate_document_quality(
        request.text,
        original_text=request.original_text,
        is_markdown=is_md,
        include_external_detectors=request.include_external_detectors,
    )
    fmt = (request.format or "json").strip().lower()
    if fmt == "csv":
        return Response(
            content=export_analysis_csv(report),
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="cloakwriter-analysis.csv"',
                "Cache-Control": "no-store",
            },
        )
    return Response(
        content=export_analysis_json(report),
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="cloakwriter-analysis.json"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/detector-check")
def detector_check(request: DetectorCheckRequest, response: Response):
    """Run honest internal forensic check plus any officially configured external detector APIs."""
    if not request.text.strip():
        raise HTTPException(422, "Enter some text to check.")
    response.headers["Cache-Control"] = "no-store"
    return run_detector_checks(request.text, include_external=request.include_external)


@router.post("/detector-retry")
def detector_retry(
    request: DetectorRetryRequest,
    response: Response,
    authorization: Optional[str] = Header(None),
):
    """
    Check current output; if any executed check does not pass, run up to max_attempts
    additional factual-safe humanization passes and keep the lowest AI-signal candidate.
    """
    response.headers["Cache-Control"] = "no-store"
    user = get_optional_user_from_token(authorization)
    user_id_str = user.id if user else "anonymous"
    if is_rate_limited(f"detretry:{user_id_str}", limit=12, window_seconds=60):
        raise HTTPException(429, "Rate limit exceeded for retry checks. Please wait a minute.")

    is_md = (
        request.preserve_markdown
        if request.preserve_markdown is not None
        else has_markdown_syntax(request.original_text)
    )
    lang = detect_language(request.original_text)

    best_text = request.current_text
    best_checks = run_detector_checks(best_text, include_external=request.include_external)
    if best_checks["all_passed"]:
        return {
            "rewritten_text": best_text,
            "detector_checks": best_checks,
            "attempts": 0,
            "retried": False,
            "improved": False,
            "passed": True,
        }

    settings = WritingSettings(keywords=request.keywords)
    settings._language = lang
    pipeline = get_standard_pipeline()

    attempts = 0
    improved = False
    retry_modes = [request.mode, RewriteMode.NATURAL]

    for attempt_idx in range(request.max_attempts):
        attempts += 1
        target_mode = retry_modes[min(attempt_idx, len(retry_modes) - 1)]
        target_level = RewriteLevel.ULTRA
        try:
            candidate = pipeline.process(
                best_text if attempt_idx == 0 else request.original_text,
                mode=target_mode,
                level=target_level,
                target_lang="en",
                preserve_markdown=is_md,
                settings=settings,
            )
        except Exception as err:
            logger.info("Detector retry attempt %d skipped (%s).", attempts, type(err).__name__)
            break

        if not candidate or candidate.strip() == best_text.strip():
            continue
        if consistency_issue(request.original_text, candidate, allow_reorder=True) is not None:
            continue
        if settings.changed_keyword(request.original_text, candidate):
            continue

        cand_checks = run_detector_checks(candidate, include_external=request.include_external)
        if cand_checks["overall_ai_percent"] < best_checks["overall_ai_percent"] or (
            cand_checks["all_passed"] and not best_checks["all_passed"]
        ):
            best_text = candidate
            best_checks = cand_checks
            improved = True
            if best_checks["all_passed"]:
                break

    qa = build_quality_analysis(
        request.original_text,
        best_text,
        mode=request.mode,
        level=request.level,
        is_markdown=is_md,
        english=(lang == "en"),
    )
    return {
        "rewritten_text": best_text,
        "detector_checks": best_checks,
        "attempts": attempts,
        "retried": True,
        "improved": improved,
        "passed": best_checks["all_passed"],
        "analysis": {
            "before": qa["before"],
            "after": qa["after"],
            "semantic_similarity": qa["semantic_similarity"],
            "paraphrasing_depth": qa["paraphrasing_depth"],
            "factual_preservation": qa["factual_preservation"],
            "content_type": qa["content_type"],
            "changed_sentences": qa["changed_sentences"],
            "preserved_entities": qa["preserved_entities"],
            "warnings": qa["warnings"],
        },
        "original_stats": qa["before"],
        "rewritten_stats": qa["after"],
        "changes": count_changes(request.original_text, best_text),
        "reading_time": compute_reading_time(best_text),
        "word_diff": compute_word_diff(request.original_text, best_text),
        "similarity_metrics": qa["similarity_metrics"],
        "ai_check": qa["ai_check"],
        "sentence_changes": qa["sentence_changes"],
        "paragraph_changes": qa["paragraph_changes"],
        "meaning_preserved": qa["meaning_preserved"],
    }


@router.post("/parse-file", response_model=FileParseResponse)
async def parse_uploaded_file(
    file: UploadFile = File(...),
    authorization: Optional[str] = Header(None),
):
    """Extracts plain text from uploaded .docx, .pdf, .txt, or .md files."""
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file was uploaded.")

    filename_lower = file.filename.lower()
    content = await file.read()

    if not content:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    if len(content) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size exceeds the 15MB maximum limit.")

    extracted_text = ""

    if filename_lower.endswith((".txt", ".md", ".markdown", ".rtf", ".csv", ".json")):
        try:
            extracted_text = content.decode("utf-8")
        except UnicodeDecodeError:
            try:
                extracted_text = content.decode("latin-1")
            except Exception:
                raise HTTPException(
                    status_code=400,
                    detail="Unable to decode text file. Please ensure it is saved in UTF-8 format.",
                )

    elif filename_lower.endswith(".docx"):
        try:
            import docx

            doc = docx.Document(io.BytesIO(content))
            paras = [p.text for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                    if row_text:
                        paras.append(row_text)
            extracted_text = "\n\n".join(paras)
        except Exception as e:
            logger.error("Failed to parse docx (%s)", type(e).__name__)
            raise HTTPException(
                status_code=400,
                detail="Could not read Word document (.docx). The file may be password protected or corrupted.",
            )

    elif filename_lower.endswith(".pdf"):
        try:
            import pypdf

            reader = pypdf.PdfReader(io.BytesIO(content))
            pages_text = []
            for page in reader.pages:
                page_t = page.extract_text()
                if page_t and page_t.strip():
                    pages_text.append(page_t.strip())
            extracted_text = "\n\n".join(pages_text)
        except Exception as e:
            logger.error("Failed to parse pdf (%s)", type(e).__name__)
            raise HTTPException(
                status_code=400,
                detail="Could not read PDF document. The file may be scanned images, password protected, or corrupted.",
            )

    else:
        raise HTTPException(
            status_code=400,
            detail="Unsupported file format. Please upload a .docx, .pdf, .txt, or .md file.",
        )

    clean_extracted = extracted_text.strip()
    if not clean_extracted:
        raise HTTPException(
            status_code=400,
            detail="No readable text could be extracted from the uploaded document.",
        )

    is_md = filename_lower.endswith((".md", ".markdown")) or has_markdown_syntax(clean_extracted)
    words = count_prose_words(clean_extracted, is_markdown=is_md)
    return FileParseResponse(
        filename=file.filename,
        text=clean_extracted,
        word_count=words,
        character_count=len(clean_extracted),
    )


@router.post("/humanize")
async def humanize_sentences_endpoint(
    request: SentenceHumanizeRequest,
    response: Response,
    authorization: Optional[str] = Header(None),
):
    """
    Sentence-by-sentence JSON humanization pipeline with span protection,
    per-sentence validation, max-2 repair retries, and zero local synonym fallback.
    Returns charged=False (HTTP 422) if validation fails after retries.
    """
    response.headers["Cache-Control"] = "no-store"
    user = get_optional_user_from_token(authorization)
    user_id_str = user.id if user else "anonymous"
    if is_rate_limited(f"humanize:{user_id_str}", limit=20, window_seconds=60):
        raise HTTPException(status_code=429, detail="Rate limit exceeded. Please wait a minute.")

    try:
        result = await humanize_sentence_by_sentence(request)
    except Exception as exc:
        logger.exception("Unhandled error in /api/humanize (%s)", type(exc).__name__)
        response.status_code = 422
        return {
            "status": "rewrite_failed",
            "charged": False,
            "message": "We could not rewrite this text safely. No usage was charged. Your text is unchanged — please retry.",
            "error_type": type(exc).__name__,
        }
    status_val = result.get("status")
    if status_val == "too_short" or status_val == "too_long":
        response.status_code = 400
    elif status_val == "rewrite_failed":
        response.status_code = 422
    elif status_val == "success" and result.get("charged") and user:
        q_inc = "UPDATE users SET usage_count = usage_count + 1 WHERE id = ?"
        execute_query(q_inc, (user.id,))
        stats = result.get("stats") or {}
        hist_id = str(uuid.uuid4())
        created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        execute_query(
            """
            INSERT INTO history (id, user_id, original_text, rewritten_text, mode, level, word_count, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                hist_id,
                user.id,
                request.text,
                result["text"],
                request.mode,
                {"light": 1, "balanced": 2, "advanced": 3, "ultra": 4}.get(request.level, 3),
                int(stats.get("words_out") or 0),
                created_at,
            ),
        )
    return result


@router.post("/humanize/signals")
def humanize_signals_endpoint(request: AICheckRequest, response: Response):
    """Pure-Python human-writing signal analyzer (instant, zero LLM/API cost)."""
    if not request.text.strip():
        raise HTTPException(422, "Enter some text to analyze.")
    response.headers["Cache-Control"] = "no-store"
    return analyze_human_signals(request.text)


@router.post("/humanize/fix-flagged")
async def humanize_fix_flagged_endpoint(
    request: SentenceHumanizeRequest,
    response: Response,
    authorization: Optional[str] = Header(None),
):
    """One-click targeted repair: rewrite only flagged sentences and return signal diff."""
    response.headers["Cache-Control"] = "no-store"
    user = get_optional_user_from_token(authorization)
    user_id_str = user.id if user else "anonymous"
    if is_rate_limited(f"humanize-fix:{user_id_str}", limit=20, window_seconds=60):
        raise HTTPException(status_code=429, detail="Rate limit exceeded. Please wait a minute.")

    try:
        result = await fix_flagged_sentences(request)
    except Exception as exc:
        logger.exception("Unhandled error in /api/humanize/fix-flagged (%s)", type(exc).__name__)
        response.status_code = 422
        return {
            "status": "rewrite_failed",
            "charged": False,
            "message": "We could not rewrite this text safely. No usage was charged. Your text is unchanged — please retry.",
            "error_type": type(exc).__name__,
        }
    status_val = result.get("status")
    if status_val in ("too_short", "too_long"):
        response.status_code = 400
    elif status_val == "rewrite_failed":
        response.status_code = 422
    elif status_val == "success" and result.get("charged") and result.get("fixed_sentence_count", 0) > 0 and user:
        execute_query("UPDATE users SET usage_count = usage_count + 1 WHERE id = ?", (user.id,))
    return result


@router.post("/humanize/restructure")
async def humanize_restructure_endpoint(
    request: RestructureRequest,
    response: Response,
    authorization: Optional[str] = Header(None),
):
    """Dedicated Document Restructuring Engine (primary reconstruction feature for Ultra mode)."""
    response.headers["Cache-Control"] = "no-store"
    user = get_optional_user_from_token(authorization)
    user_id_str = user.id if user else "anonymous"
    if is_rate_limited(f"humanize-restructure:{user_id_str}", limit=15, window_seconds=60):
        raise HTTPException(status_code=429, detail="Rate limit exceeded. Please wait a minute.")

    try:
        result = await restructure_document(request)
    except Exception as exc:
        logger.exception("Unhandled error in /api/humanize/restructure (%s)", type(exc).__name__)
        response.status_code = 422
        return {
            "status": "rewrite_failed",
            "charged": False,
            "message": "We could not restructure this document safely. No usage was charged. Your text is unchanged — please retry.",
            "error_type": type(exc).__name__,
        }

    status_val = result.get("status")
    if status_val in ("too_short", "too_long"):
        response.status_code = 400
    elif status_val == "rewrite_failed":
        response.status_code = 422
    elif status_val == "success" and result.get("charged") and user:
        execute_query("UPDATE users SET usage_count = usage_count + 1 WHERE id = ?", (user.id,))
        stats = result.get("structure_diff") or {}
        hist_id = str(uuid.uuid4())
        created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        execute_query(
            """
            INSERT INTO history (id, user_id, original_text, rewritten_text, mode, level, word_count, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                hist_id,
                user.id,
                request.text,
                result["text"],
                request.mode,
                {"light": 1, "balanced": 2, "advanced": 3, "ultra": 4}.get(request.level, 4),
                int(stats.get("words_out") or 0),
                created_at,
            ),
        )
    return result


@router.post("/rewrite", response_model=RewriteResponse)
def rewrite_text(
    request: RewriteRequest,
    response: Response,
    authorization: Optional[str] = Header(None),
):
    """Main rewrite endpoint with 7-stage processing, Ultra reconstruction, and authoritative quality analysis."""
    response.headers["Cache-Control"] = "no-store"
    user = get_optional_user_from_token(authorization)
    return _execute_rewrite_pipeline(request, user)


@router.post("/rewrite/stream")
def rewrite_text_stream(
    request: RewriteRequest,
    authorization: Optional[str] = Header(None),
):
    """Streaming NDJSON endpoint emitting real pipeline stage progress and final completed document."""
    user = get_optional_user_from_token(authorization)
    # Validate inputs & limits synchronously before starting the stream
    _prepare_rewrite_context(request, user)

    event_queue: queue.Queue[Optional[str]] = queue.Queue()

    def on_progress(stage: int, label: str) -> None:
        event_queue.put(
            json.dumps({"type": "progress", "stage": stage, "total_stages": 7, "label": label}) + "\n"
        )

    def worker() -> None:
        try:
            response = _execute_rewrite_pipeline(request, user, on_progress=on_progress)
            event_queue.put(json.dumps({"type": "complete", "data": response.model_dump()}) + "\n")
        except HTTPException as exc:
            event_queue.put(json.dumps({"type": "error", "status_code": exc.status_code, "detail": exc.detail}) + "\n")
        except Exception:
            event_queue.put(json.dumps({"type": "error", "status_code": 500, "detail": "Rewrite stream failed."}) + "\n")
        finally:
            event_queue.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def event_iter():
        while True:
            item = event_queue.get()
            if item is None:
                break
            yield item

    return StreamingResponse(event_iter(), media_type="application/x-ndjson")


@router.post("/rewrite/async")
def start_async_rewrite(
    request: RewriteRequest,
    background_tasks: BackgroundTasks,
    authorization: Optional[str] = Header(None),
):
    """Start a background document rewrite job (useful for long documents)."""
    user = get_optional_user_from_token(authorization)
    _prepare_rewrite_context(request, user)
    job_id = create_job(document_id=request.request_id, user_id=user.id if user else "anonymous")

    def run_job():
        def on_progress(stage: int, label: str):
            update_job(job_id, status="processing", stage=stage, stage_label=label, progress=int(stage / 7 * 100))

        try:
            update_job(job_id, status="processing", stage=1, stage_label="Starting", progress=5)
            result = _execute_rewrite_pipeline(request, user, on_progress=on_progress, job_id=job_id)
            update_job(job_id, status="completed", stage=7, stage_label="Completed", progress=100, result=result.model_dump())
        except HTTPException as exc:
            update_job(job_id, status="cancelled" if exc.status_code == 499 else "failed", error=str(exc.detail))
        except Exception:
            update_job(job_id, status="failed", error="Background processing failed.")

    background_tasks.add_task(run_job)
    return {"document_id": job_id, "status": "queued"}


@router.get("/rewrite/jobs/{job_id}")
def get_rewrite_job(job_id: str):
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found.")
    return job


@router.post("/rewrite/jobs/{job_id}/cancel")
def cancel_rewrite_job(job_id: str):
    cancel_job(job_id)
    return {"document_id": job_id, "status": "cancelled"}


@router.post("/rewrite/sentence")
def rewrite_single_sentence(
    request: SentenceRewriteRequest,
    authorization: Optional[str] = Header(None),
):
    """Generate alternative phrasings for a single sentence while keeping facts and protected keywords."""
    user = get_optional_user_from_token(authorization)
    user_id = user.id if user else "anonymous"
    if is_rate_limited(f"sent:{user_id}", limit=60, window_seconds=60):
        raise HTTPException(429, "Rate limit exceeded for sentence rewrites.")

    rewriter = TextRewriter()
    try:
        with generation_budget():
            alternatives = rewriter.rewrite_sentence_alternatives(
                sentence=request.sentence,
                context=request.context,
                mode=request.mode,
                level=request.level,
                count=request.count,
                keywords=request.keywords,
            )
    except Exception:
        # Graceful local plain-language fallback
        from humanizer import humanize as local_humanize
        fallback = local_humanize(request.sentence, intensity=0.7, mode=request.mode.value)
        alternatives = [fallback] if fallback and fallback != request.sentence else [request.sentence]

    valid_alternatives: list[str] = []
    for alt in alternatives:
        if consistency_issue(request.sentence, alt, allow_reorder=(int(request.level) >= 3)) is None:
            if alt not in valid_alternatives:
                valid_alternatives.append(alt)

    if not valid_alternatives:
        valid_alternatives = [alternatives[0] if alternatives else request.sentence]

    return {
        "original": request.sentence,
        "alternatives": valid_alternatives[: request.count],
        "mode": request.mode.value,
        "intensity": _LEVEL_TO_INTENSITY_NAME.get(int(request.level), "moderate"),
    }


@router.get("/dictionary/{word}")
def dictionary_lookup(word: str, response: Response):
    """Look up meanings, synonyms (ranked by wordfreq when installed), antonyms, and simple-word equivalents."""
    if not word.strip() or len(word.strip()) > 64:
        raise HTTPException(422, "Provide a valid word (1–64 characters).")
    response.headers["Cache-Control"] = "no-store"
    return lookup_word(word.strip())


@router.get("/system/metrics")
def system_metrics():
    """Operational memory and model readiness diagnostics."""
    return {
        "memory": get_memory_snapshot(),
        "humanizer_engine": HUMANIZER_ENGINE,
        "local_models": get_model_manager().status(),
        "dictionary_backends": dictionary_capabilities(),
        "status": "ok",
    }


@router.get("/user/history")
async def get_user_history(current_user: UserResponse = Depends(get_current_user_from_token)):
    """Retrieve past humanizations history for the logged-in user."""
    q_get = """
        SELECT id, original_text, rewritten_text, mode, level, word_count, created_at
        FROM history
        WHERE user_id = ?
        ORDER BY created_at DESC
        LIMIT 100
    """
    rows = fetch_all(q_get, (current_user.id,))
    results = []
    for r in rows:
        results.append({
            "id": r["id"],
            "original_text": r["original_text"],
            "rewritten_text": r["rewritten_text"],
            "mode": r.get("mode") or "standard",
            "level": r.get("level", 2),
            "word_count": r.get("word_count", 0),
            "created_at": str(r["created_at"]),
        })
    return results
