"""Rewrite in context, keeping a safe alternative for each paragraph."""

import logging
import re
import time
from functools import lru_cache

from ai_checker import AICheckEngine
from config import MAX_RETRIES, RewriteLevel, RewriteMode
from analyzer import calculate_grammar_score
from humanizer import extract_final_output, humanize
from markdown_handler import humanize_markdown_document
from plain_language import sentences
from prompts import build_naturalness_polish_prompt
from rewriter import TextRewriter, generation_budget
from writing import WritingSettings, style_profile, writing_profile
from similarity import semantic_similarity
from rewrite_quality import candidate_issue, consistency_issue, reading_cost

logger = logging.getLogger(__name__)
_BREAK = re.compile(r"(\n[ \t]*\n(?:[ \t]*\n)*)")
_LIST = re.compile(r"^([ \t]*(?:[-*+•]|\d+[.)])\s+(?:[^:\n]{1,35}: )?)(.*)$")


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


class StandardHumanizePipeline:
    def __init__(self, rewriter: TextRewriter | None = None, **kwargs):
        self.rewriter = rewriter or TextRewriter()

    @generation_budget()
    def run_standard_chain(
        self, text: str, target_lang: str = "en", mode: RewriteMode = RewriteMode.STANDARD,
        level: RewriteLevel = RewriteLevel.MODERATE, apply_detection_feedback: bool = True,
        preserve_markdown: bool = False, settings: WritingSettings | None = None,
        notes: list[str] | None = None,
    ) -> dict:
        if not text or not text.strip():
            return {"result": text, "steps": [], "processing_time_ms": 0, "ai_report": None}

        start = time.monotonic()
        mode, level = RewriteMode(mode), RewriteLevel(level)
        intensity = {1: 0.4, 2: 0.7, 3: 1.0, 4: 1.0}[level]
        simple = mode in (RewriteMode.SIMPLE, RewriteMode.CONCISE)
        settings = settings or WritingSettings()
        personal = mode == RewriteMode.PERSONAL
        profile = settings.author_profile() if personal else None
        flexible = (mode == RewriteMode.ADVANCED or level >= RewriteLevel.HEAVY) and not preserve_markdown
        parts = [text.strip()] if flexible else _BREAK.split(text.strip())
        originals = parts[::2]
        steps = []

        def local_edit(source: str) -> str:
            if settings._language not in ("en", "und"):
                return source
            if settings.language and not settings.language.lower().startswith(("en", "english")):
                return source
            style, strength = mode.value, intensity
            if profile:
                style = "natural" if profile["contractions"] else "standard"
                strength = 1.0 if profile["average_sentence_words"] <= 14 else 0.4
            edited = humanize(source, intensity=strength, mode=style)
            if settings.changed_keyword(source, edited) or consistency_issue(source, edited):
                return source
            return edited

        def cost(prose: str, source: str) -> float:
            score = reading_cost(prose, simple)
            stats = style_profile(prose)
            score += 2 * len(stats["generic_phrases"])
            if profile:
                actual = writing_profile([prose], language=settings._language)
                score += min(3, abs(actual["average_sentence_words"] - profile["average_sentence_words"]) / 5)
                score += min(1, abs(actual["short_sentence_percent"] - profile["short_sentence_percent"]) / 50)
                score += min(1, abs(actual["contractions_per_100_words"] - profile["contractions_per_100_words"]) / 4)
            if settings.word_count:
                target = settings.word_count * len(source.split()) / len(text.split())
                score += min(4, 4 * abs(len(prose.split()) - target) / max(target, 1))
            return score

        model_edits = set()
        for i, source in enumerate(originals):
            parts[2 * i] = local_edit(source)

        def consider(raw: str, stage: str) -> str:
            clean = extract_final_output(raw) if isinstance(raw, str) else ""
            drafts = [clean] if flexible else _BREAK.split(clean.replace("\r\n", "\n"))[::2]
            issues = []
            if len(drafts) != len(originals):
                issues.append("Keep every paragraph in its original position.")
            else:
                for i, (source, draft) in enumerate(zip(originals, drafts)):
                    problem = candidate_issue(source, draft)
                    if settings.changed_keyword(source, draft):
                        problem = "Restore the exact protected keywords."
                    if settings.copied_sample(source, draft):
                        problem = "Remove wording copied from the style references."
                    if problem:
                        issues.append(problem)
                        continue
                    if not personal:
                        polished = local_edit(draft)
                        if not candidate_issue(source, polished):
                            draft = polished
                    current = parts[2 * i]
                    if draft == current or draft == source:
                        if i not in model_edits and (personal or mode == RewriteMode.PARAPHRASE):
                            issues.append("Rephrase the unchanged passage using the requested style and sentence structure.")
                        continue
                    if calculate_grammar_score(draft)[1] > calculate_grammar_score(current)[1]:
                        issues.append("Fix grammar and incomplete sentences.")
                        continue
                    if settings._language == "en" and len(source.split()) >= 12:
                        similarity = semantic_similarity(source, draft)
                        if similarity is not None and similarity < 50:
                            issues.append("Restore the main point and supporting details in this paragraph.")
                            continue
                    delta = cost(draft, source) - cost(current, source)
                    if delta <= (0.75 if i not in model_edits else -0.01):
                        parts[2 * i] = draft
                        model_edits.add(i)
                    else:
                        issues.append("Simplify crowded sentences and remove generic wording.")
            output = "".join(parts)
            if settings.word_count and abs(len(output.split()) - settings.word_count) > 0.1 * settings.word_count:
                issues.append("Move closer to the word count without adding or dropping facts.")
            steps.append({"step": len(steps) + 1, "engine": stage, "output": output, "length": len(output)})
            return " ".join(dict.fromkeys(issues))

        try:
            options = {"settings": settings} if settings._language != "und" or settings.model_dump(exclude_defaults=True) else {}
            raw = self.rewriter.rewrite(text, mode, level, preserve_markdown=preserve_markdown, **options)
        except Exception as error:
            logger.info("Using local plain-language edit (%s).", type(error).__name__)
            steps.append({"step": 1, "engine": "Local editor", "output": "".join(parts),
                          "length": sum(map(len, parts))})
            if notes is not None:
                notes.append("The model was unavailable. Only local editing rules ran. Try again later for a model rewrite.")
        else:
            feedback = consider(raw, "First draft")
            for attempt in range(MAX_RETRIES):
                if not feedback and (attempt or level < RewriteLevel.HEAVY):
                    break
                system, user = build_naturalness_polish_prompt(
                    "".join(parts), text, mode, level, preserve_markdown, settings, feedback
                )
                try:
                    review = self.rewriter._call_llm(
                        system, user, temperature=0.35, frequency_penalty=0.0, presence_penalty=0.0,
                    )
                except Exception as error:
                    logger.info("Keeping earlier edit (%s).", type(error).__name__)
                    break
                feedback = consider(review, "Clarity review")
            if not model_edits and notes is not None and "".join(parts).split() != text.split():
                notes.append("The model draft offered no safe improvement over the local edit. The local edit was kept.")

        result = "".join(parts)
        # Detector scores are diagnostic only. Never sacrifice meaning to lower a score.
        report = AICheckEngine.analyze(result).to_dict() if apply_detection_feedback else None
        return {"result": result, "steps": steps, "processing_time_ms": int((time.monotonic() - start) * 1000),
                "ai_report": report}

    def process(
        self, text: str, mode: RewriteMode = RewriteMode.STANDARD,
        level: RewriteLevel = RewriteLevel.MODERATE, target_lang: str = "en",
        preserve_markdown: bool = False, settings: WritingSettings | None = None,
        notes: list[str] | None = None,
    ) -> str:
        if not text or not text.strip():
            return text

        def rewrite(chunk: str, structured: bool = False) -> str:
            return self.run_standard_chain(
                chunk, target_lang, mode, level, apply_detection_feedback=False,
                preserve_markdown=structured, settings=settings, notes=notes,
            )["result"]

        # Collect only editable prose, then render with the same parser. Protected
        # headings, links, code and list prefixes never become model output.
        def render(edit):
            if preserve_markdown:
                return humanize_markdown_document(text, edit)
            output = []
            for line in text.split("\n"):
                match = _LIST.match(line)
                prefix, body = match.groups() if match else ("", line)
                output.append(prefix + edit(body) if len(body.split()) >= 3 else line)
            return "\n".join(output)

        if preserve_markdown or any(_LIST.match(line) for line in text.split("\n")):
            chunks = []
            def collect(chunk):
                chunks.append(chunk)
                return chunk
            render(collect)
            if not chunks:
                return text
            revised = _BREAK.split(rewrite("\n\n".join(chunks), structured=True))[::2]
            if len(revised) != len(chunks):
                return text
            edits = iter(revised)
            return render(lambda _: next(edits))

        if level != RewriteLevel.LIGHT and mode != RewriteMode.PERSONAL and not (settings and settings.keywords):
            text = _readable_paragraphs(text)
        return rewrite(text)


@lru_cache(maxsize=1)
def get_standard_pipeline() -> StandardHumanizePipeline:
    return StandardHumanizePipeline()
