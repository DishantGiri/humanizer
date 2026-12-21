"""
7-Stage Context-Aware Advanced Humanization Engine.

Stage 1: Analyze the complete original document.
Stage 2: Extract facts, names, dates, citations, arguments, technical terminology, and protected keywords.
Stage 3: Generate a structured representation of the ideas.
Stage 4: Rewrite according to the selected writing mode and editing intensity.
Stage 5: Review grammar, clarity, coherence, and readability.
Stage 6: Compare original and rewritten documents using semantic embeddings and factual validation.
Stage 7: Correct only sections with identified problems.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
import re
import time
from typing import Callable, Optional

from rapidfuzz import fuzz

from ai_checker import AICheckEngine
from analyzer import calculate_grammar_score
from config import MAX_RETRIES, RewriteLevel, RewriteMode
from humanizer import extract_final_output, humanize as apply_local_plain_edit
from markdown_handler import humanize_markdown_document
from plain_language import sentences
from rewriter import TextRewriter, generation_budget, get_token_usage
from rewrite_quality import candidate_issue, consistency_issue, reading_cost
from services.document_analyzer import analyze_document
from services.document_processor import check_not_cancelled
from services.prompt_manager import build_naturalness_polish_prompt, build_targeted_section_prompt
from prompts.cloakwriter_prompts import matches_short_essay
from services.semantic_validator import validate_paragraphs_and_document
from services.simple_dictionary import apply_simple_words, normalize_typography
from writing import WritingSettings, style_profile, writing_profile

logger = logging.getLogger(__name__)
_BREAK = re.compile(r"(\n[ \t]*\n(?:[ \t]*\n)*)")
_LIST = re.compile(r"^([ \t]*(?:[-*+•]|\d+[.)])\s+(?:[^:\n]{1,35}: )?)(.*)$")

ProgressCallback = Optional[Callable[[int, str], None]]


def _readable_paragraphs(text: str) -> str:
    """Give dense plain text a break at a sentence introducing a related idea."""
    if len(text.split()) < 130 or re.search(r'[\n"“”()]', text):
        return text
    parts = sentences(text)
    paragraphs = []
    start = 0
    size = 0
    for i, sentence in enumerate(parts):
        shift = re.match(r"^(?:But|However|Meanwhile|For example|In contrast|Next|Instead|Later)\b", sentence)
        if i >= start + 2 and i <= len(parts) - 2 and (size >= 100 or (size >= 55 and shift)):
            paragraphs.append(" ".join(parts[start:i]))
            start, size = i, 0
        size += len(sentence.split())
    paragraphs.append(" ".join(parts[start:]))
    return "\n\n".join(paragraphs)


def _emit(cb: ProgressCallback, stage: int, label: str) -> None:
    if cb is not None:
        try:
            cb(stage, label)
        except Exception:
            pass


class SevenStageHumanizeEngine:
    """Orchestrates the 7-stage humanization pipeline without blocking structural Ultra edits."""

    def __init__(self, rewriter: Optional[TextRewriter] = None):
        self.rewriter = rewriter or TextRewriter()

    @generation_budget()
    def run_chain(
        self,
        text: str,
        target_lang: str = "en",
        mode: RewriteMode = RewriteMode.STANDARD,
        level: RewriteLevel = RewriteLevel.MODERATE,
        apply_detection_feedback: bool = True,
        preserve_markdown: bool = False,
        settings: Optional[WritingSettings] = None,
        notes: Optional[list[str]] = None,
        job_id: Optional[str] = None,
        on_progress: ProgressCallback = None,
    ) -> dict:
        if not text or not text.strip():
            return {"result": text, "steps": [], "processing_time_ms": 0, "ai_report": None, "token_usage": get_token_usage()}

        start = time.monotonic()
        mode, level = RewriteMode(mode), RewriteLevel(level)
        level_val = int(level)
        intensity = {1: 0.4, 2: 0.7, 3: 1.0, 4: 1.0}[level_val]
        simple = mode in (RewriteMode.SIMPLE, RewriteMode.CONCISE)
        preserve_register = mode in (RewriteMode.ACADEMIC, RewriteMode.FORMAL, RewriteMode.CREATIVE) or level_val >= 3
        settings = settings or WritingSettings()
        personal = mode == RewriteMode.PERSONAL
        profile = settings.author_profile() if personal else None

        # Stage 1 & 2 & 3: Document analysis, fact/entity extraction, structured ideas
        check_not_cancelled(job_id)
        _emit(on_progress, 1, "Analyzing document structure and linguistics")
        doc_intel = analyze_document(text, protected_keywords=settings.keywords, is_markdown=preserve_markdown)
        _emit(on_progress, 2, "Extracting facts, entities, and protected keywords")
        structured_ideas = doc_intel["structured_ideas"]
        _emit(on_progress, 3, "Building structured representation of ideas")

        format_override = bool(settings.short_essay or settings.social_post)
        allow_reorder = level_val >= RewriteLevel.HEAVY or mode == RewriteMode.ADVANCED or format_override
        flexible = format_override or ((mode == RewriteMode.ADVANCED or level_val >= RewriteLevel.HEAVY) and not preserve_markdown)
        parts = [text.strip()] if flexible else _BREAK.split(text.strip())
        originals = parts[::2]
        steps: list[dict] = []

        def local_edit(source: str) -> str:
            if settings._language not in ("en", "und"):
                return source
            if settings.language and not settings.language.lower().startswith(("en", "english")):
                return source
            style, strength = mode.value, intensity
            if profile:
                style = "natural" if profile["contractions"] else "standard"
                strength = 1.0 if profile["average_sentence_words"] <= 14 else 0.4
            edited = apply_local_plain_edit(source, intensity=strength, mode=style)
            if settings.changed_keyword(source, edited) or consistency_issue(source, edited):
                return source
            return edited

        def cost(prose: str, source: str) -> float:
            score = reading_cost(prose, simple, preserve_register=preserve_register)
            stats = style_profile(prose)
            score += 2 * len(stats["generic_phrases"])
            if profile:
                actual = writing_profile([prose], language=settings._language)
                score += min(3, abs(actual["average_sentence_words"] - profile["average_sentence_words"]) / 5)
                score += min(1, abs(actual["short_sentence_percent"] - profile["short_sentence_percent"]) / 50)
                score += min(1, abs(actual["contractions_per_100_words"] - profile["contractions_per_100_words"]) / 4)
            if settings.word_count:
                target = settings.word_count * len(source.split()) / max(1, len(text.split()))
                score += min(4, 4 * abs(len(prose.split()) - target) / max(target, 1))
            return score

        # Keep originals as baseline for ALL levels so we never seed drafts with naive
        # local synonym swaps; local_edit only runs if the LLM provider is completely offline.
        model_edits: set[int] = set()

        def consider(raw: str, stage_label: str) -> str:
            clean = extract_final_output(raw) if isinstance(raw, str) else ""
            drafts = [clean] if flexible else [d.strip() for d in _BREAK.split(clean.replace("\r\n", "\n"))[::2] if d.strip()]
            if not flexible and len(drafts) != len(originals):
                # Also allow single-newline paragraph separation when model omits blank lines
                alt_drafts = [ln.strip() for ln in clean.replace("\r\n", "\n").splitlines() if ln.strip()]
                if len(alt_drafts) == len(originals):
                    drafts = alt_drafts
            issues: list[str] = []
            if len(drafts) != len(originals):
                issues.append("Keep every paragraph in its original position.")
            else:
                for i, (source, draft) in enumerate(zip(originals, drafts)):
                    draft = draft.strip()
                    problem = candidate_issue(source, draft, allow_reorder=allow_reorder, format_override=format_override)
                    if settings.short_essay and not matches_short_essay(draft):
                        problem = (
                            "Format the output as one Markdown H1 heading ('# Topic: An Essay'), "
                            "followed by a blank line and exactly three prose paragraphs separated by blank lines."
                        )
                    if settings.changed_keyword(source, draft):
                        problem = "Restore the exact protected keywords."
                    if settings.copied_sample(source, draft):
                        problem = "Remove wording copied from the style references."
                    if problem:
                        issues.append(problem)
                        continue

                    current = parts[2 * i]
                    def _norm_ws(t: str) -> str:
                        return t.replace("\u2011", "-").replace("\u00a0", " ").strip()
                    if _norm_ws(draft) == _norm_ws(current) or _norm_ws(draft) == _norm_ws(source):
                        if i not in model_edits and (personal or mode == RewriteMode.PARAPHRASE or level_val >= RewriteLevel.ULTRA):
                            issues.append("Rephrase the unchanged passage using the requested style and sentence structure.")
                        continue

                    # In Ultra mode, reject near-verbatim copies on substantial text so Stage 5 retries
                    if level_val >= RewriteLevel.ULTRA and len(source.split()) >= 25 and i not in model_edits:
                        lexical_sim = fuzz.ratio(_norm_ws(source), _norm_ws(draft))
                        if lexical_sim > 90:
                            issues.append("Reconstruct the passage using different sentence architecture while preserving every fact.")
                            continue

                    if calculate_grammar_score(draft)[1] > calculate_grammar_score(current)[1]:
                        issues.append("Fix grammar and incomplete sentences.")
                        continue

                    if settings._language == "en" and len(source.split()) >= 12:
                        min_sem = 30 if level_val >= RewriteLevel.ULTRA else (38 if level_val == RewriteLevel.HEAVY else 50)
                        import humanize_pipeline as _hp
                        sim_fn = getattr(_hp, "semantic_similarity", None)
                        if sim_fn is None:
                            from similarity import semantic_similarity as sim_fn
                        similarity = sim_fn(source, draft)
                        if similarity is not None and similarity < min_sem:
                            issues.append("Restore the main point and supporting details in this paragraph.")
                            continue

                    delta = cost(draft, source) - cost(current, source)
                    # On initial accept, every factual, grammar, semantic, and novelty gate above
                    # has already passed; use a generous style-cost ceiling so valid scholarly or
                    # structural rewrites are never discarded back to unchanged_original.
                    if i not in model_edits:
                        allowed_delta = 24.0 if preserve_register else (16.0 if level_val >= RewriteLevel.HEAVY else 10.0)
                    else:
                        allowed_delta = -0.01
                    if delta <= allowed_delta:
                        parts[2 * i] = draft
                        model_edits.add(i)
                    else:
                        issues.append("Simplify crowded sentences and remove generic wording.")

            output = "".join(parts)
            if settings.word_count and abs(len(output.split()) - settings.word_count) > 0.1 * settings.word_count:
                issues.append("Move closer to the word count without adding or dropping facts.")
            steps.append({"step": len(steps) + 1, "engine": stage_label, "output": output, "length": len(output)})
            return " ".join(dict.fromkeys(issues))

        fallback_reason = "none"
        # Stage 4: Mode & intensity rewriting
        check_not_cancelled(job_id)
        _emit(on_progress, 4, f"Rewriting in {mode.value} mode ({level.name.lower()} intensity)")
        try:
            options: dict = {}
            if settings._language != "und" or settings.model_dump(exclude_defaults=True):
                options["settings"] = settings
            if level_val >= RewriteLevel.ULTRA:
                options["structured_ideas"] = structured_ideas
            raw = self.rewriter.rewrite(text, mode, level, preserve_markdown=preserve_markdown, **options)
        except Exception as error:
            fallback_reason = "model_unavailable"
            logger.info("Using local plain-language edit (%s).", type(error).__name__)
            for i, source in enumerate(originals):
                parts[2 * i] = local_edit(source)
            steps.append({
                "step": 1,
                "engine": "Local editor",
                "output": "".join(parts),
                "length": sum(map(len, parts)),
            })
            if notes is not None:
                notes.append("The model was unavailable. Only local editing rules ran. Try again later for a model rewrite.")
        else:
            # Stage 5 & 6: Grammar, clarity, semantic & factual review
            check_not_cancelled(job_id)
            _emit(on_progress, 5, "Reviewing grammar, clarity, and readability")
            feedback = consider(raw, "First draft")
            _emit(on_progress, 6, "Validating semantic meaning and factual integrity")

            # Retry loop (Stages 5–6): retry failed drafts at higher temperature with specific feedback.
            for attempt in range(MAX_RETRIES):
                check_not_cancelled(job_id)
                if not feedback and model_edits:
                    break
                if not feedback and not attempt and level_val < RewriteLevel.HEAVY:
                    break
                _emit(on_progress, 7, "Refining sections that need targeted fixes")
                retry_note = feedback
                if not model_edits:
                    retry_note = (
                        f"Your previous draft was not accepted ({feedback or 'too close to original'}). "
                        "Produce a fresh, thoroughly reworded rewrite of the source text in the requested mode "
                        "while keeping every fact, actor, number, plural, verb agreement, and meaning intact."
                    )
                system, user = build_naturalness_polish_prompt(
                    "".join(parts), text, mode, level, preserve_markdown, settings, retry_note
                )
                try:
                    review = self.rewriter._call_llm(
                        system, user, temperature=min(1.0, (0.55 if level_val < 3 else 0.7) + 0.15 * attempt),
                        frequency_penalty=0.0, presence_penalty=0.0,
                        prefer_fallback_model=(attempt >= 1),
                    )
                except Exception as error:
                    logger.info("Keeping earlier edit (%s).", type(error).__name__)
                    break
                feedback = consider(review, "Clarity review")

            # Stage 7: Targeted per-section repair ONLY for paragraphs that still have identified issues (capped at 3 to prevent stalls)
            if feedback and not flexible and len(originals) > 1:
                _emit(on_progress, 7, "Repairing sections with identified issues")
                repaired_count = 0
                for idx, orig_para in enumerate(originals):
                    if repaired_count >= 3:
                        break
                    draft_para = parts[2 * idx]
                    para_issue = candidate_issue(orig_para, draft_para, allow_reorder=allow_reorder, format_override=format_override)
                    if para_issue or (idx not in model_edits and draft_para == orig_para):
                        repaired_count += 1
                        try:
                            sys_p, usr_p = build_targeted_section_prompt(
                                draft_para, orig_para, mode, level,
                                [para_issue or "Reconstruct this paragraph around its main idea while preserving all facts."],
                                preserve_markdown=preserve_markdown, settings=settings,
                            )
                            fixed_para = extract_final_output(
                                self.rewriter._call_llm(sys_p, usr_p, temperature=0.5, frequency_penalty=0.1, presence_penalty=0.0)
                            )
                            if (
                                fixed_para
                                and fixed_para != orig_para
                                and not candidate_issue(orig_para, fixed_para, allow_reorder=allow_reorder, format_override=format_override)
                                and not settings.changed_keyword(orig_para, fixed_para)
                            ):
                                parts[2 * idx] = fixed_para
                                model_edits.add(idx)
                        except Exception:
                            pass

            if not model_edits:
                # Never fall back to naive local synonym replacement; report rewrite_failed so usage is not charged.
                fallback_reason = "rewrite_failed"
                if notes is not None:
                    notes.append("We could not rewrite this text safely after retries. No usage was charged.")

        result = "".join(parts)
        report = AICheckEngine.analyze(result).to_dict() if apply_detection_feedback else None
        validation = validate_paragraphs_and_document(
            text, result, level=level, english=(settings._language == "en")
        )
        return {
            "result": result,
            "steps": steps,
            "processing_time_ms": int((time.monotonic() - start) * 1000),
            "ai_report": report,
            "validation": validation,
            "token_usage": get_token_usage(),
            "fallback_reason": fallback_reason,
        }

    def process(
        self,
        text: str,
        mode: RewriteMode = RewriteMode.STANDARD,
        level: RewriteLevel = RewriteLevel.MODERATE,
        target_lang: str = "en",
        preserve_markdown: bool = False,
        settings: Optional[WritingSettings] = None,
        notes: Optional[list[str]] = None,
        job_id: Optional[str] = None,
        on_progress: ProgressCallback = None,
    ) -> str:
        if not text or not text.strip():
            return text

        def rewrite_block(chunk: str, structured: bool = False) -> str:
            return self.run_chain(
                chunk,
                target_lang,
                mode,
                level,
                apply_detection_feedback=False,
                preserve_markdown=structured,
                settings=settings,
                notes=notes,
                job_id=job_id,
                on_progress=on_progress,
            )["result"]

        def render(edit):
            if preserve_markdown:
                return humanize_markdown_document(text, edit)
            output = []
            for line in text.split("\n"):
                match = _LIST.match(line)
                prefix, body = match.groups() if match else ("", line)
                output.append(prefix + edit(body) if len(body.split()) >= 3 else line)
            return "\n".join(output)

        if settings and (settings.short_essay or settings.social_post):
            return rewrite_block(text, structured=False)

        if preserve_markdown or any(_LIST.match(line) for line in text.split("\n")):
            chunks: list[str] = []

            def collect(chunk: str) -> str:
                chunks.append(chunk)
                return chunk

            render(collect)
            if not chunks:
                return text

            # Batch markdown prose into bounded ~350-word groups so long ChatGPT
            # markdown articles never go out in one huge request (live-site >60s hang).
            groups: list[list[str]] = []
            cur_group: list[str] = []
            cur_words = 0
            for c in chunks:
                cw = len(c.split())
                if cur_group and cur_words + cw > 350:
                    groups.append(cur_group)
                    cur_group = [c]
                    cur_words = cw
                else:
                    cur_group.append(c)
                    cur_words += cw
            if cur_group:
                groups.append(cur_group)

            deadline = time.monotonic() + 90.0
            revised: list[str] = []
            for group in groups:
                check_not_cancelled(job_id)
                if time.monotonic() >= deadline:
                    revised.extend(group)
                    if notes is not None:
                        notes.append("Some later markdown sections were kept unchanged to avoid a timeout.")
                    continue
                if len(group) == 1:
                    revised.append(rewrite_block(group[0], structured=True))
                    continue
                combined_out = rewrite_block("\n\n".join(group), structured=True)
                parts = [p.strip() for p in _BREAK.split(combined_out)[::2] if p.strip()]
                if len(parts) != len(group):
                    alt_parts = [ln.strip() for ln in combined_out.replace("\r\n", "\n").splitlines() if ln.strip()]
                    if len(alt_parts) == len(group):
                        parts = alt_parts
                if len(parts) == len(group):
                    revised.extend(parts)
                else:
                    # Bounded parallel fallback (max 3 workers) with deadline — never 20+ serial retries.
                    group_out = list(group)
                    remaining_budget = max(0.0, deadline - time.monotonic())
                    if remaining_budget > 5.0:
                        with ThreadPoolExecutor(max_workers=min(3, len(group))) as pool:
                            future_map = {
                                pool.submit(rewrite_block, item, True): idx
                                for idx, item in enumerate(group)
                            }
                            try:
                                for fut in as_completed(future_map, timeout=min(45.0, remaining_budget)):
                                    idx = future_map[fut]
                                    try:
                                        res = fut.result()
                                        if res and res.strip():
                                            group_out[idx] = res
                                    except Exception:
                                        pass
                            except TimeoutError:
                                if notes is not None:
                                    notes.append("One markdown section timed out and kept its original wording.")
                    revised.extend(group_out)

            edits = iter(revised)
            return render(lambda _: next(edits))

        if level != RewriteLevel.LIGHT and mode != RewriteMode.PERSONAL and not (settings and settings.keywords):
            text = _readable_paragraphs(text)

        # Chunk long plain documents (>380 words) by paragraph (or sentence) boundaries so every
        # batch stays fast and safely within provider TPM limits (preventing 4-5+ paragraph stalls).
        total_words = len(text.split())
        if total_words > 380:
            paras = [p.strip() for p in _BREAK.split(text.strip())[::2] if p.strip()]
            if len(paras) == 1:
                # Single-paragraph long text: split by sentences into ~320-word chunks
                sents = sentences(paras[0])
                paras = []
                cur: list[str] = []
                cur_w = 0
                for s in sents:
                    sw = len(s.split())
                    if cur and cur_w + sw > 320:
                        paras.append(" ".join(cur))
                        cur = [s]
                        cur_w = sw
                    else:
                        cur.append(s)
                        cur_w += sw
                if cur:
                    paras.append(" ".join(cur))
            if len(paras) > 1:
                batches: list[str] = []
                current_batch: list[str] = []
                current_count = 0
                for para in paras:
                    pw = len(para.split())
                    if current_batch and current_count + pw > 320:
                        batches.append("\n\n".join(current_batch))
                        current_batch = [para]
                        current_count = pw
                    else:
                        current_batch.append(para)
                        current_count += pw
                if current_batch:
                    batches.append("\n\n".join(current_batch))
                if len(batches) > 1:
                    return "\n\n".join(rewrite_block(b) for b in batches)

        return rewrite_block(text)
