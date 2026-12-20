"""Optional mode-aware LLM editorial reviewer (second pass over local or draft output)."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Sequence

from config import RewriteLevel, RewriteMode
from rewriter import TextRewriter
from services.factual_validator import validate_facts
from services.grammar_validator import validate_grammar

logger = logging.getLogger(__name__)


class EditorialReviewer:
    """Applies V5 editorial review via the existing LLM with factual and grammar safety gates."""

    def __init__(self, rewriter: Optional[TextRewriter] = None):
        self.rewriter = rewriter

    def review(
        self,
        original: str,
        candidate: str,
        mode: RewriteMode = RewriteMode.NATURAL,
        level: RewriteLevel = RewriteLevel.ULTRA,
        protected_keywords: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        if not candidate or not candidate.strip():
            return {"text": original, "applied": False, "reason": "empty_candidate"}

        rewriter = self.rewriter or TextRewriter()
        try:
            reviewed = rewriter.editorial_review(
                original_text=original,
                rewritten_text=candidate,
                mode=mode,
                level=level,
                protected_keywords=list(protected_keywords) if protected_keywords else None,
            )
        except Exception as err:
            logger.info("Editorial review skipped (%s); keeping prior draft.", type(err).__name__)
            return {"text": candidate, "applied": False, "reason": f"provider_error:{type(err).__name__}"}

        if not reviewed or not reviewed.strip():
            return {"text": candidate, "applied": False, "reason": "empty_review"}

        allow_reorder = int(level) >= int(RewriteLevel.HEAVY)
        fact_res = validate_facts(
            original,
            reviewed,
            protected_keywords=protected_keywords,
            allow_reorder=allow_reorder,
        )
        if not fact_res["passed"]:
            return {
                "text": candidate,
                "applied": False,
                "reason": f"fact_check_failed:{','.join(fact_res['reasons'])}",
            }

        gram_res = validate_grammar(original, reviewed)
        if not gram_res["passed"]:
            return {
                "text": candidate,
                "applied": False,
                "reason": f"grammar_check_failed:{','.join(gram_res['reasons'])}",
            }

        return {
            "text": reviewed,
            "applied": reviewed.strip() != candidate.strip(),
            "reason": "ok",
        }
