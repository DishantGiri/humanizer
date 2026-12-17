"""
Standard Humanize Pipeline Module.

Groq-only 2-pass direct humanization strategy:

Pass 1: Full structural rewrite — breaks AI sentence patterns, varies starters,
         targets human sentence-length statistics (~18-23 word average).

Pass 2: Naturalness polish — targeted cleanup of any remaining AI signals,
         sentence variety enforcement, contraction injection.

Step 3: Detection-guided feedback loop (forensic AI checker + stat validator).
"""

import re
import time
import logging
import random
from typing import Optional, Dict, List, Any, Tuple

_rng = random.Random()

from config import RewriteMode, RewriteLevel
from rewriter import TextRewriter, RewriteError
from humanizer import (
    humanize,
    clean_erroneous_punctuation,
    enforce_short_sentences,
    enforce_short_sentences_aggressive,
    disrupt_sentence_rhythm,
    strip_formatting_artifacts,
    signal_targeted_cleanup,
    normalize_word_complexity,
    inject_pronoun_subjects,
    inject_micro_sentences,
    break_participial_tails,
    extract_final_output,
    grammar_repair,
    fix_sentence_fragments,
)
from analyzer import calculate_grammar_score
from ai_checker import AICheckEngine
from validators import validate_human_statistics
from prompts import build_naturalness_polish_prompt, build_targeted_surgical_prompt
from markdown_handler import humanize_markdown_document

logger = logging.getLogger(__name__)


class StandardHumanizePipeline:
    """
    Production-grade Groq-only 2-pass humanization pipeline with
    detection-guided feedback loop.
    """

    def __init__(
        self,
        rewriter: Optional[TextRewriter] = None,
        *args,
        **kwargs,
    ):
        self.rewriter = rewriter or TextRewriter()

    @staticmethod
    def _clean_candidate(text: str, mode_val: str, preserve_markdown: bool = False) -> str:
        """Apply deterministic non-destructive cleanup without flattening burstiness."""
        out = extract_final_output(text) or text.strip()
        out = strip_formatting_artifacts(out, preserve_markdown=preserve_markdown)
        out = break_participial_tails(out)
        out = signal_targeted_cleanup(out, mode=mode_val, preserve_markdown=preserve_markdown)
        out = disrupt_sentence_rhythm(out, short_threshold=8)
        out = fix_sentence_fragments(out)
        out = grammar_repair(out)
        out = clean_erroneous_punctuation(out)
        return out.strip()

    @staticmethod
    def _score_candidate(candidate: str, original_text: str) -> Tuple[float, Dict[str, Any]]:
        """
        Composite penalty score (lower is better) for Best-of-N candidate selection.
        Balances AI forensic score, burstiness CV, participial tails, grammar quality,
        word-count parity, and numeric fact retention.
        """
        report = AICheckEngine.analyze(candidate)
        report_dict = report.to_dict()
        raw_stats = report.raw_text_stats or {}

        _, grammar_issues = calculate_grammar_score(candidate)
        cv = float(raw_stats.get("cv", 0.0) or 0.0)
        part_tails = int(raw_stats.get("participial_tails", 0) or 0)

        penalty = float(report.overall_score) * 3.0
        penalty += float(grammar_issues) * 2.5
        penalty += float(part_tails) * 1.5

        if raw_stats.get("sentence_count", 0) >= 4 and cv < 0.36:
            penalty += (0.36 - cv) * 10.0

        orig_words = max(1, len(original_text.split()))
        cand_words = len(candidate.split())
        ratio = cand_words / orig_words
        if ratio < 0.72:
            penalty += (0.72 - ratio) * 25.0
        elif ratio > 1.28:
            penalty += (ratio - 1.28) * 15.0

        orig_nums = set(re.findall(r'\b\d+(?:\.\d+)?%?\b', original_text))
        if orig_nums:
            cand_nums = set(re.findall(r'\b\d+(?:\.\d+)?%?\b', candidate))
            missing_nums = len(orig_nums - cand_nums)
            penalty += missing_nums * 4.0

        return penalty, report_dict

    def _call_llm_with_options(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 1.22,
        frequency_penalty: Optional[float] = 0.45,
        presence_penalty: Optional[float] = 0.30,
        prefer_fallback_model: bool = False,
    ) -> str:
        try:
            return self.rewriter._call_llm(
                system_prompt,
                user_prompt,
                temperature=temperature,
                frequency_penalty=frequency_penalty,
                presence_penalty=presence_penalty,
                prefer_fallback_model=prefer_fallback_model,
            )
        except TypeError:
            return self.rewriter._call_llm(system_prompt, user_prompt)

    def run_standard_chain(
        self,
        text: str,
        target_lang: str = "en",
        mode: RewriteMode = RewriteMode.STANDARD,
        level: RewriteLevel = RewriteLevel.MODERATE,
        apply_detection_feedback: bool = True,
        preserve_markdown: bool = False,
    ) -> Dict[str, Any]:
        """
        Executes the multi-pass humanization chain with Best-of-N candidate selection,
        forensic detection-guided feedback, and guarded grammar polish.
        """
        if not text or not text.strip():
            return {
                "result": text,
                "steps": [],
                "processing_time_ms": 0,
                "ai_report": None,
            }

        start_time = time.time()
        steps = []
        mode_val = mode.value if hasattr(mode, "value") else str(mode)
        intensity = 0.4 if level == 1 else (0.7 if level == 2 else 1.0)
        original_word_count = len(text.split())

        # ── Pass 1: Full structural rewrite ────────────────────────────────────
        logger.info("Pipeline Pass 1: Structural humanization rewrite")
        try:
            if preserve_markdown:
                try:
                    pass1_raw = self.rewriter.rewrite(text, mode, level, preserve_markdown=True)
                except TypeError:
                    pass1_raw = self.rewriter.rewrite(text, mode, level)
            else:
                pass1_raw = self.rewriter.rewrite(text, mode, level)
        except Exception as e1:
            logger.warning("Pass 1 LLM rewrite failed: %s. Falling back to rule-based humanizer.", e1)
            pass1_raw = humanize(text, intensity=intensity, original_text=text, mode=mode_val, preserve_markdown=preserve_markdown)

        pass1_out = self._clean_candidate(pass1_raw, mode_val, preserve_markdown=preserve_markdown)
        best_text = pass1_out
        best_score, best_report = self._score_candidate(best_text, text)

        steps.append({
            "step": 1,
            "engine": "Groq LLM",
            "direction": "Structural humanization rewrite",
            "output": pass1_out,
            "length": len(pass1_out),
        })

        # ── Pass 2: Cross-model / high-perplexity naturalness polish ───────────
        logger.info("Pipeline Pass 2: Naturalness polish pass")
        step2_out = pass1_out
        try:
            polish_system, polish_user = build_naturalness_polish_prompt(
                best_text, original_word_count, ai_report=best_report, mode=mode_val, preserve_markdown=preserve_markdown
            )
            polish_result = self._call_llm_with_options(
                polish_system,
                polish_user,
                temperature=1.22,
                frequency_penalty=0.45,
                presence_penalty=0.30,
                prefer_fallback_model=True,
            )
            if polish_result and len(polish_result.split()) >= max(4, int(original_word_count * 0.72)):
                cand2 = self._clean_candidate(polish_result, mode_val, preserve_markdown=preserve_markdown)
                if cand2:
                    step2_out = cand2
                    cand2_score, cand2_report = self._score_candidate(cand2, text)
                    if cand2_score <= best_score:
                        best_text = cand2
                        best_score = cand2_score
                        best_report = cand2_report
                        logger.info("Pass 2 accepted (score %.2f, AI=%d/27).", cand2_score, cand2_report["overall_score"])
                    else:
                        logger.info(
                            "Pass 2 discarded by Best-of-N selector (%.2f > %.2f); keeping Pass 1.",
                            cand2_score, best_score,
                        )
            else:
                logger.warning("Pass 2 polish output too short or empty; using Pass 1 output.")
        except Exception as e2:
            logger.warning("Pass 2 naturalness polish failed: %s. Using Pass 1 output.", e2)

        steps.append({
            "step": 2,
            "engine": "Groq LLM",
            "direction": "Naturalness polish pass",
            "output": step2_out,
            "length": len(step2_out),
        })

        # ── Step 3: Detection-Guided Iterative Feedback Loop ──────────────────
        final_result = best_text
        ai_report = best_report

        if apply_detection_feedback:
            logger.info("Pipeline Step 3: Detection-Guided Feedback Verification")

            max_feedback_passes = 2
            for pass_num in range(max_feedback_passes):
                report = AICheckEngine.analyze(final_result)
                ai_report = report.to_dict()
                is_stat_valid, stat_reason, _ = validate_human_statistics(final_result)

                if report.overall_score <= 3 and is_stat_valid:
                    logger.info(
                        "Detection feedback PASS %d: Score %d/27 (Human). Done.",
                        pass_num + 1, report.overall_score,
                    )
                    break

                logger.info(
                    "Detection feedback PASS %d trigger (Score: %d/27, Valid: %s, Reason: %s).",
                    pass_num + 1, report.overall_score, is_stat_valid, stat_reason,
                )

                # Pass A: Targeted rule-based surgery (keeps only if it improves/matches best_score)
                cand_regex = signal_targeted_cleanup(final_result, mode=mode_val, preserve_markdown=preserve_markdown)
                cand_regex = break_participial_tails(cand_regex)
                cand_regex = normalize_word_complexity(cand_regex)
                cand_regex = enforce_short_sentences_aggressive(cand_regex, max_words=28)
                cand_regex = disrupt_sentence_rhythm(cand_regex, short_threshold=8)
                cand_regex = inject_pronoun_subjects(cand_regex, _rng)
                cand_regex = fix_sentence_fragments(cand_regex)
                cand_regex = grammar_repair(cand_regex)
                cand_regex = clean_erroneous_punctuation(cand_regex)

                regex_score, regex_report = self._score_candidate(cand_regex, text)
                if regex_score <= best_score:
                    final_result = cand_regex
                    best_score = regex_score
                    ai_report = regex_report

                is_stat_valid_after, _, _ = validate_human_statistics(final_result)
                if ai_report["overall_score"] <= 3 and is_stat_valid_after:
                    logger.info("Signal cleanup brought score to %d/27. Done.", ai_report["overall_score"])
                    break

                # Pass B: Forensic surgical LLM repass (first pass only)
                if pass_num == 0 and (ai_report["overall_score"] >= 4 or not is_stat_valid_after):
                    try:
                        surg_system, surg_user = build_targeted_surgical_prompt(
                            final_result, text, ai_report, mode=mode_val, preserve_markdown=preserve_markdown
                        )
                        surg_raw = self._call_llm_with_options(
                            surg_system,
                            surg_user,
                            temperature=1.25,
                            frequency_penalty=0.50,
                            presence_penalty=0.35,
                            prefer_fallback_model=True,
                        )
                        if surg_raw and len(surg_raw.split()) >= max(4, int(original_word_count * 0.72)):
                            cand_surg = self._clean_candidate(surg_raw, mode_val, preserve_markdown=preserve_markdown)
                            surg_score, surg_report = self._score_candidate(cand_surg, text)
                            if surg_score < best_score or (
                                surg_score <= best_score and surg_report["overall_score"] < ai_report["overall_score"]
                            ):
                                final_result = cand_surg
                                best_score = surg_score
                                ai_report = surg_report
                                logger.info(
                                    "Forensic surgical repass accepted (score %.2f, AI=%d/27).",
                                    surg_score, surg_report["overall_score"],
                                )
                    except Exception as burst_err:
                        logger.warning("Detection feedback repass failed: %s", burst_err)

        # ── Step 4: Guarded Grammar Polish ────────────────────────────────────
        # Skip LLM grammar polish completely when deterministic grammar check is clean,
        # and reject any polish output that re-introduces AI tells.
        _, pre_polish_issues = calculate_grammar_score(final_result)
        pre_polish_ai_score = AICheckEngine.analyze(final_result).overall_score

        if pre_polish_issues > 0 and len(final_result.split()) >= 15:
            logger.info("Pipeline Step 4: Guarded LLM grammar polish (%d issues)", pre_polish_issues)
            try:
                polished_raw = self.rewriter.grammar_polish(final_result)
                if polished_raw and len(polished_raw.split()) >= int(len(final_result.split()) * 0.85):
                    polished = strip_formatting_artifacts(polished_raw, preserve_markdown=preserve_markdown)
                    polished = break_participial_tails(polished)
                    polished = clean_erroneous_punctuation(polished)
                    _, post_polish_issues = calculate_grammar_score(polished)
                    post_polish_ai_score = AICheckEngine.analyze(polished).overall_score
                    if post_polish_issues <= pre_polish_issues and post_polish_ai_score <= pre_polish_ai_score + 1:
                        final_result = polished
                        logger.info("Guarded grammar polish accepted.")
                    else:
                        logger.info(
                            "Guarded grammar polish rejected (issues %d->%d, AI %d->%d).",
                            pre_polish_issues, post_polish_issues, pre_polish_ai_score, post_polish_ai_score,
                        )
            except Exception as gp_err:
                logger.warning("Grammar polish failed: %s. Keeping pre-polish result.", gp_err)

        final_result = grammar_repair(final_result)
        ai_report = AICheckEngine.analyze(final_result).to_dict()
        elapsed_ms = int((time.time() - start_time) * 1000)

        return {
            "result": final_result,
            "steps": steps,
            "processing_time_ms": elapsed_ms,
            "ai_report": ai_report,
        }

    def process(
        self,
        text: str,
        mode: RewriteMode = RewriteMode.STANDARD,
        level: RewriteLevel = RewriteLevel.MODERATE,
        target_lang: str = "en",
        preserve_markdown: bool = False,
    ) -> str:
        """
        Main entry point for processing text while preserving list and paragraph structure.
        """
        if not text or not text.strip():
            return text

        if preserve_markdown:
            return humanize_markdown_document(
                text,
                lambda chunk: self.run_standard_chain(
                    chunk,
                    target_lang=target_lang,
                    mode=mode,
                    level=level,
                    preserve_markdown=True,
                )["result"],
            )

        lines = text.split('\n')
        is_list = len(lines) >= 2 and any(
            line.strip().startswith(('-', '*', '•', '1.', '2.', '3.', '4.', '5.', '6.', '7.', '8.', '9.')) or
            (':' in line and len(line.split(':')[0].split()) <= 4)
            for line in lines if line.strip()
        )

        mode_val = mode.value if hasattr(mode, "value") else str(mode)

        if is_list:
            rewritten_lines = []
            for line in lines:
                stripped = line.strip()
                if not stripped:
                    rewritten_lines.append("")
                    continue

                prefix = ""
                core = stripped
                for marker in ('-', '*', '•', '1.', '2.', '3.', '4.', '5.', '6.', '7.', '8.', '9.'):
                    if stripped.startswith(marker):
                        prefix = marker + " "
                        core = stripped[len(marker):].strip()
                        break

                if ":" in core and len(core.split(":")[0].split()) <= 4:
                    parts = core.split(":", 1)
                    key, val = parts[0].strip(), parts[1].strip()
                    val_res = self.run_standard_chain(val, target_lang=target_lang, mode=mode, level=level)
                    rewritten_lines.append(f"{prefix}{key}: {val_res['result']}")
                else:
                    line_res = self.run_standard_chain(core, target_lang=target_lang, mode=mode, level=level)
                    rewritten_lines.append(f"{prefix}{line_res['result']}")
            return "\n".join(rewritten_lines)

        orig_paras = [p.strip() for p in text.split('\n\n') if p.strip()]

        # Long documents: process paragraph by paragraph to avoid truncation
        if len(orig_paras) > 1 and len(text.split()) > 400:
            rewritten_paras = []
            for para in orig_paras:
                res = self.run_standard_chain(para, target_lang=target_lang, mode=mode, level=level)
                rewritten_paras.append(res["result"])
            return "\n\n".join(rewritten_paras)

        # Single paragraph or medium document: run cohesive pipeline
        res = self.run_standard_chain(text, target_lang=target_lang, mode=mode, level=level)
        return res["result"]


_pipeline_instance: Optional[StandardHumanizePipeline] = None


def get_standard_pipeline() -> StandardHumanizePipeline:
    """Singleton getter for StandardHumanizePipeline."""
    global _pipeline_instance
    if _pipeline_instance is None:
        _pipeline_instance = StandardHumanizePipeline()
    return _pipeline_instance
