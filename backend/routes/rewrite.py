"""
API routes for the rewrite pipeline with MySQL history logging and 10-humanization limit enforcement.
"""

import uuid
import logging
from typing import Optional
import io
from datetime import datetime
from fastapi import APIRouter, HTTPException, Header, Depends, UploadFile, File
from pydantic import BaseModel, Field

from config import RewriteMode, RewriteLevel, MAX_INPUT_LENGTH, MIN_INPUT_WORDS
from analyzer import analyze
from utils import count_changes, compute_reading_time, sanitize_input, compute_word_diff
from rewrite_quality import consistency_issue
from writing import WritingSettings, keyword_count, detect_language, profile_comparison
from routes.profiles import saved_profile
from db import execute_query, fetch_all, fetch_one
from routes.auth import get_optional_user_from_token, get_current_user_from_token, UserResponse
from cache_limiter import get_cached_rewrite, set_cached_rewrite, is_rate_limited
from similarity import calculate_similarity_metrics
from nlp_analyzer import analyze_text_nlp
from ai_checker import AICheckEngine
from humanize_pipeline import get_standard_pipeline
from markdown_handler import has_markdown_syntax

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["rewrite"])

# ── Models ──────────────────────────────────────────────────────────────────

class RewriteRequest(WritingSettings):
    text: str = Field(..., min_length=1, description="The text to rewrite")
    mode: RewriteMode = Field(default=RewriteMode.STANDARD, description="Rewrite style mode")
    level: RewriteLevel = Field(default=RewriteLevel.MODERATE, description="Rewrite intensity level (1-4)")
    preserve_markdown: Optional[bool] = Field(
        default=None,
        description="Preserve Markdown structure and keep headings/tables verbatim. Auto-detected if omitted.",
    )


class AnalyzeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_INPUT_LENGTH, description="The text to analyze")


class AICheckRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_INPUT_LENGTH, description="The text to analyze for AI forensic signals")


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


class RewriteResponse(BaseModel):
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
    word_diff: list[dict]
    is_markdown: bool = False


# ── Endpoints ───────────────────────────────────────────────────────────────

@router.post("/analyze")
def analyze_text(request: AnalyzeRequest):
    if not request.text.strip():
        raise HTTPException(422, "Enter some text to analyze.")
    return {**analyze(request.text).to_dict(), "detected_language": detect_language(request.text)}


@router.post("/ai-check")
async def run_ai_check(request: AICheckRequest):
    """
    Forensic AI detection endpoint implementing Signals A through I (0 to 27 points).
    """
    if not request.text.strip():
        raise HTTPException(422, "Enter some text to analyze.")
    report = AICheckEngine.analyze(request.text)
    return report.to_dict()

@router.post("/parse-file", response_model=FileParseResponse)
async def parse_uploaded_file(
    file: UploadFile = File(...),
    authorization: Optional[str] = Header(None)
):
    """
    Extracts plain text from uploaded .docx, .pdf, .txt, or .md files.
    """
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file was uploaded.")

    filename_lower = file.filename.lower()
    content = await file.read()

    if not content:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    if len(content) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size exceeds the 15MB maximum limit.")

    extracted_text = ""

    if filename_lower.endswith(('.txt', '.md', '.markdown', '.rtf', '.csv', '.json')):
        try:
            extracted_text = content.decode('utf-8')
        except UnicodeDecodeError:
            try:
                extracted_text = content.decode('latin-1')
            except Exception:
                raise HTTPException(status_code=400, detail="Unable to decode text file. Please ensure it is saved in UTF-8 format.")

    elif filename_lower.endswith('.docx'):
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
            logger.error("Failed to parse docx: %s", e)
            raise HTTPException(status_code=400, detail="Could not read Word document (.docx). The file may be password protected or corrupted.")

    elif filename_lower.endswith('.pdf'):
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
            logger.error("Failed to parse pdf: %s", e)
            raise HTTPException(status_code=400, detail="Could not read PDF document. The file may be scanned images, password protected, or corrupted.")

    else:
        raise HTTPException(
            status_code=400,
            detail="Unsupported file format. Please upload a .docx, .pdf, .txt, or .md file."
        )

    clean_extracted = extracted_text.strip()
    if not clean_extracted:
        raise HTTPException(
            status_code=400,
            detail="No readable text could be extracted from the uploaded document."
        )

    words = len(clean_extracted.split())
    return FileParseResponse(
        filename=file.filename,
        text=clean_extracted,
        word_count=words,
        character_count=len(clean_extracted)
    )


@router.post("/rewrite", response_model=RewriteResponse)
def rewrite_text(
    request: RewriteRequest,
    authorization: Optional[str] = Header(None)
):
    """
    Main rewrite endpoint. Enforces 10 free humanization usage limits for free tier accounts.
    """
    user = get_optional_user_from_token(authorization)
    user_id_str = user.id if user else "anonymous"

    # Step A: Rate limiting check (Redis sliding window)
    if is_rate_limited(user_id_str, limit=30, window_seconds=60):
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded. Please wait a minute before making more rewrite requests."
        )

    # Plan Limits Config (Humanizations per day)
    plan_limits = {
        'free': {'max_words': 400, 'max_usage': 10},
        'starter': {'max_words': 1000, 'max_usage': 30},
        'plus': {'max_words': 1000, 'max_usage': 30},
        'pro': {'max_words': 2500, 'max_usage': 80},
        'enterprise': {'max_words': 5000, 'max_usage': 250},
    }

    user_plan = user.plan if (user and hasattr(user, 'plan') and user.plan) else 'free'
    cfg = plan_limits.get(user_plan, plan_limits['free'])

    # Enforce Daily Usage Limits (reset every 24h)
    daily_usage_count = 0
    if user:
        today_start = datetime.utcnow().strftime('%Y-%m-%d 00:00:00')
        daily_usage_row = fetch_one(
            "SELECT COUNT(*) as cnt FROM history WHERE user_id = ? AND created_at >= ?",
            (user.id, today_start)
        )
        daily_usage_count = daily_usage_row["cnt"] if (daily_usage_row and "cnt" in daily_usage_row) else user.usage_count

    if user and daily_usage_count >= cfg['max_usage']:
        raise HTTPException(
            status_code=403,
            detail=f"{user_plan.capitalize()} plan limit reached ({cfg['max_usage']} humanizations per day used). Please upgrade your plan to continue or try again tomorrow."
        )

    # Enforce Word Count Limits
    input_word_count = len(request.text.strip().split())
    if input_word_count < MIN_INPUT_WORDS:
        raise HTTPException(
            status_code=400,
            detail=f"Text must be at least {MIN_INPUT_WORDS} words."
        )
    if input_word_count > cfg['max_words']:
        raise HTTPException(
            status_code=400,
            detail=f"Your {user_plan.capitalize()} plan allows up to {cfg['max_words']} words per input. This text has {input_word_count} words. Please upgrade to a higher plan for larger word limits."
        )

    if len(request.text) > MAX_INPUT_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=f"Input text exceeds maximum absolute length of {MAX_INPUT_LENGTH} characters."
        )

    is_markdown = (
        request.preserve_markdown
        if request.preserve_markdown is not None
        else has_markdown_syntax(request.text)
    )

    if is_markdown:
        clean_text = request.text.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not clean_text:
            raise HTTPException(status_code=400, detail="Input text is empty after sanitization.")
        doc_title, text_body = None, clean_text
    else:
        # Compare the rewrite with the user's actual wording and punctuation.
        clean_text = sanitize_input(request.text.replace("\r\n", "\n").replace("\r", "\n"))
        if not clean_text:
            raise HTTPException(status_code=400, detail="Input text is empty after sanitization.")

        def extract_document_title(text: str) -> tuple[Optional[str], str]:
            if not text:
                return None, text
            lines = [l.strip() for l in text.strip().split('\n') if l.strip()]
            if not lines:
                return None, text
            first_line = lines[0]
            words = first_line.split()
            is_title = False
            if first_line.startswith(('#', 'Title:', 'TITLE:', 'Heading:', 'HEADING:')):
                is_title = True
            elif len(words) <= 12 and not any(punct in first_line for punct in ('.', '!', '?', ';', ':')):
                is_title = True

            if is_title and len(lines) > 1:
                title = first_line
                body_start_idx = text.find(first_line) + len(first_line)
                body_text = text[body_start_idx:].strip()
                return title, body_text
            return None, text

        doc_title, text_body = extract_document_title(clean_text)

    settings = WritingSettings.model_validate(request.model_dump(include=set(WritingSettings.model_fields)))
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

    custom = bool(settings.model_dump(exclude_defaults=True))
    notes = []
    cache_mode = f"voice-v5:{request.mode.value}" + (":md" if is_markdown else "")

    # Step B: Check Redis cache
    cached_output = None if custom else get_cached_rewrite(clean_text, cache_mode, request.level.value)
    if cached_output:
        logger.info("Serving rewrite from Redis cache.")
        rewritten = cached_output
    else:
        try:
            pipeline = get_standard_pipeline()
            target_text = text_body if doc_title else clean_text

            rewritten = pipeline.process(
                target_text,
                mode=request.mode,
                level=request.level,
                target_lang="en",
                preserve_markdown=is_markdown,
                settings=settings, notes=notes,
            )

            # Re-attach document title if present
            if doc_title:
                rewritten = f"{doc_title}\n\n{rewritten}"

            if settings.changed_keyword(clean_text, rewritten):
                rewritten = clean_text
                notes.append("The original was kept because a protected keyword changed.")
        except Exception as e:
            logger.error("Rewrite error: %s", e)
            raise HTTPException(
                status_code=500,
                detail="Text humanization service is temporarily busy. Please try again in a few seconds."
            )

    # Validate the assembled document, including titles, Markdown and cached text.
    issue = consistency_issue(clean_text, rewritten)
    if issue:
        rewritten = clean_text
        notes.append("The draft failed a consistency check. The original text is shown.")
    changed = rewritten.split() != clean_text.split()
    if not changed:
        notes.append("No wording changed. This request did not count toward your daily limit.")

    # Step C: RapidFuzz & SentenceTransformers Similarity Metrics
    sim_metrics = calculate_similarity_metrics(clean_text, rewritten, english=settings._language == "en")

    # Step D: spaCy NLP Analysis
    nlp_data = analyze_text_nlp(rewritten)

    meaning_preserved = issue is None and sim_metrics["meaning_preservation_score"] >= 50
    meaning_reason = issue or (
        "Local consistency and text similarity checks passed. Review important facts."
        if meaning_preserved else "Low text similarity. Compare the rewrite with the original."
    )

    # Step E: Textstat, word diff stats & forensic AI-check
    original_stats = analyze(clean_text)
    rewritten_stats = analyze(rewritten)
    changes = count_changes(clean_text, rewritten)
    reading_time = compute_reading_time(rewritten)
    word_diff = compute_word_diff(clean_text, rewritten)
    ai_check_data = AICheckEngine.analyze(rewritten).to_dict()

    if changed and meaning_preserved and not (cached_output or custom or notes):
        set_cached_rewrite(clean_text, cache_mode, request.level.value, rewritten)

    # Do not spend a daily rewrite on unchanged or rejected text.
    if user and changed:
        q_inc = "UPDATE users SET usage_count = usage_count + 1 WHERE id = ?"
        execute_query(q_inc, (user.id,))
        
        hist_id = str(uuid.uuid4())
        word_cnt = rewritten_stats.word_count
        created_at = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
        
        q_hist = """
            INSERT INTO history (id, user_id, original_text, rewritten_text, mode, level, word_count, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        execute_query(q_hist, (hist_id, user.id, clean_text, rewritten, request.mode.value, int(request.level), word_cnt, created_at))

    author = settings.author_profile()
    return RewriteResponse(
        rewritten=rewritten,
        original_stats=original_stats.to_dict(),
        rewritten_stats=rewritten_stats.to_dict(),
        changes=changes,
        reading_time=reading_time,
        meaning_preserved=meaning_preserved,
        meaning_reason=meaning_reason,
        editing_note=" ".join(notes),
        detected_language=settings._language,
        style_comparison=profile_comparison(author, rewritten, settings._language) if author else None,
        keyword_counts=[{"keyword": k, "before": keyword_count(clean_text, k),
                         "after": keyword_count(rewritten, k)} for k in settings.keywords],
        meaning_preservation_score=sim_metrics.get("meaning_preservation_score", 95.0),
        similarity_metrics=sim_metrics,
        nlp_analysis=nlp_data,
        ai_check=ai_check_data,
        word_diff=word_diff,
        is_markdown=is_markdown,
    )


@router.get("/user/history")
async def get_user_history(current_user: UserResponse = Depends(get_current_user_from_token)):
    """
    Retrieve past humanizations history for the logged-in user.
    """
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
            "created_at": str(r["created_at"])
        })
    return results
