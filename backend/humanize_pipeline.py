"""Rewrite pipeline facade backed by the 7-stage context-aware humanization engine."""

import logging
from functools import lru_cache
from typing import Optional

from config import RewriteLevel, RewriteMode
from rewriter import TextRewriter
from similarity import semantic_similarity
from services.humanizer import ProgressCallback, SevenStageHumanizeEngine, _readable_paragraphs
from writing import WritingSettings

logger = logging.getLogger(__name__)


class StandardHumanizePipeline:
    """Backward-compatible wrapper around SevenStageHumanizeEngine."""

    def __init__(self, rewriter: Optional[TextRewriter] = None, **kwargs):
        self.rewriter = rewriter or TextRewriter()
        self.engine = SevenStageHumanizeEngine(rewriter=self.rewriter)

    def run_standard_chain(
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
        return self.engine.run_chain(
            text=text,
            target_lang=target_lang,
            mode=mode,
            level=level,
            apply_detection_feedback=apply_detection_feedback,
            preserve_markdown=preserve_markdown,
            settings=settings,
            notes=notes,
            job_id=job_id,
            on_progress=on_progress,
        )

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
        return self.engine.process(
            text=text,
            mode=mode,
            level=level,
            target_lang=target_lang,
            preserve_markdown=preserve_markdown,
            settings=settings,
            notes=notes,
            job_id=job_id,
            on_progress=on_progress,
        )


@lru_cache(maxsize=1)
def get_standard_pipeline() -> StandardHumanizePipeline:
    return StandardHumanizePipeline()
