"""Rewrite in context, keeping a safe alternative for each paragraph."""

import logging
import re
import time
from functools import lru_cache

from ai_checker import AICheckEngine
from config import RewriteLevel, RewriteMode
from humanizer import extract_final_output, humanize
from markdown_handler import humanize_markdown_document
from plain_language import sentences
from prompts import build_naturalness_polish_prompt
from rewriter import TextRewriter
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

    def run_standard_chain(
        self, text: str, target_lang: str = "en", mode: RewriteMode = RewriteMode.STANDARD,
        level: RewriteLevel = RewriteLevel.MODERATE, apply_detection_feedback: bool = True,
        preserve_markdown: bool = False,
    ) -> dict:
        if not text or not text.strip():
            return {"result": text, "steps": [], "processing_time_ms": 0, "ai_report": None}

        start = time.monotonic()
        mode, level = RewriteMode(mode), RewriteLevel(level)
        intensity = {1: 0.4, 2: 0.7, 3: 1.0}[level]
        simple = mode in (RewriteMode.SIMPLE, RewriteMode.CONCISE)
        parts = _BREAK.split(text.strip())
        originals = parts[::2]
        steps = []

        # Markdown has already been parsed into prose and protected tokens by process().
        def edit(prose: str) -> str:
            return humanize(prose, intensity=intensity, mode=mode.value)

        model_edits = set()
        for i, source in enumerate(originals):
            local = edit(source)
            if not consistency_issue(source, local):
                parts[2 * i] = local

        def consider(raw: str, stage: str) -> None:
            if not isinstance(raw, str):
                return
            drafts = _BREAK.split(extract_final_output(raw).replace("\r\n", "\n"))[::2]
            accepted = 0
            if len(drafts) == len(originals):
                for i, (source, draft) in enumerate(zip(originals, drafts)):
                    if candidate_issue(source, draft):
                        continue
                    cleaned = edit(draft)
                    if not consistency_issue(draft, cleaned):
                        draft = cleaned
                    current = parts[2 * i]
                    if draft == current or draft == source:
                        continue
                    # On a tie, prefer the first model edit over the local copy,
                    # but don't keep churning a good draft in later passes.
                    delta = reading_cost(draft, simple) - reading_cost(current, simple)
                    if delta < 0 or (delta == 0 and i not in model_edits):
                        parts[2 * i] = draft
                        model_edits.add(i)
                        accepted += 1
            output = "".join(parts)
            steps.append({"step": len(steps) + 1, "engine": stage, "accepted": accepted,
                          "output": output, "length": len(output)})

        try:
            raw = self.rewriter.rewrite(text, mode, level, preserve_markdown=preserve_markdown)
        except Exception as error:
            logger.info("Using local plain-language edit (%s).", type(error).__name__)
            steps.append({"step": 1, "engine": "Local editor", "output": "".join(parts),
                          "length": sum(map(len, parts))})
        else:
            consider(raw, "First draft")
            # Light edits need only one call. Review other drafts against the
            # source, including any paragraphs the first pass could not preserve.
            if level != RewriteLevel.LIGHT:
                system, user = build_naturalness_polish_prompt(
                    "".join(parts), text, mode, level, preserve_markdown
                )
                try:
                    consider(self.rewriter._call_llm(
                        system, user, temperature=0.35, frequency_penalty=0.0, presence_penalty=0.0,
                    ), "Clarity review")
                except Exception as error:
                    logger.info("Keeping first edit (%s).", type(error).__name__)

        result = "".join(parts)
        # Detector scores are diagnostic only. Never sacrifice meaning to lower a score.
        report = AICheckEngine.analyze(result).to_dict() if apply_detection_feedback else None
        return {"result": result, "steps": steps, "processing_time_ms": int((time.monotonic() - start) * 1000),
                "ai_report": report}

    def process(
        self, text: str, mode: RewriteMode = RewriteMode.STANDARD,
        level: RewriteLevel = RewriteLevel.MODERATE, target_lang: str = "en",
        preserve_markdown: bool = False,
    ) -> str:
        if not text or not text.strip():
            return text

        def rewrite(chunk: str) -> str:
            return self.run_standard_chain(
                chunk, target_lang, mode, level, apply_detection_feedback=False,
                preserve_markdown=preserve_markdown,
            )["result"]

        if preserve_markdown:
            return humanize_markdown_document(text, rewrite)

        lines = text.split("\n")
        if any(_LIST.match(line) for line in lines):
            for i, line in enumerate(lines):
                match = _LIST.match(line)
                prefix, body = match.groups() if match else ("", line)
                if len(body.split()) >= 3:
                    lines[i] = prefix + rewrite(body)
            return "\n".join(lines)

        # Batch nearby paragraphs for context. Keep original whitespace between
        # batches. Large single paragraphs can be divided at sentence boundaries.
        if level != RewriteLevel.LIGHT and len(text.split()) >= 130:
            text = _readable_paragraphs(text)
        blocks = _BREAK.split(text)
        start, words = 0, 0
        output = []
        for i in range(0, len(blocks), 2):
            size = len(blocks[i].split())
            if words and words + size > 400:
                output.extend([rewrite("".join(blocks[start:i - 1])), blocks[i - 1]])
                start, words = i, 0
            words += size
        output.append(rewrite("".join(blocks[start:])))
        return "".join(output)


@lru_cache(maxsize=1)
def get_standard_pipeline() -> StandardHumanizePipeline:
    return StandardHumanizePipeline()
