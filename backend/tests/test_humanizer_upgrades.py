"""
Regression & verification tests for the upgraded humanizer pipeline,
participial-tail surgery, clean vocabulary maps, Best-of-N selection,
and offline analyzer fallback.
"""

import csv
import os
import sys
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from ai_checker import AICheckEngine, BANNED_VOCAB_MAP
from analyzer import analyze
from config import RewriteLevel, RewriteMode
from humanize_pipeline import StandardHumanizePipeline
from humanizer import (
    AI_REPLACEMENTS,
    break_participial_tails,
    disrupt_sentence_rhythm,
    humanize,
)
from rewriter import TextRewriter


class TestHumanizerUpgrades(unittest.TestCase):
    def test_break_participial_tails_removes_ai_suffix_clauses(self):
        ai_text = (
            "Modern teams adopt automated testing pipelines across their services, "
            "ensuring that regressions never reach production environments during weekly releases. "
            "Engineers also track latency budgets closely, leading to faster incident resolution across regions."
        )
        cleaned = break_participial_tails(ai_text)
        self.assertNotIn(", ensuring that", cleaned.lower())
        self.assertNotIn(", leading to", cleaned.lower())
        self.assertIn("That makes sure", cleaned)
        self.assertIn("That leads to", cleaned)

    def test_ai_replacements_contain_zero_banned_words(self):
        banned_keys = set(BANNED_VOCAB_MAP.keys())
        for phrase, options in AI_REPLACEMENTS.items():
            for opt in options:
                opt_lower = opt.lower().strip(" ,.")
                for bw in banned_keys:
                    if bw in ("in today's", "often", "typically"):
                        continue
                    self.assertNotIn(
                        bw,
                        opt_lower.split(),
                        f"AI_REPLACEMENTS['{phrase}'] contains banned word '{bw}' in option '{opt}'",
                    )

    def test_disrupt_rhythm_preserves_isolated_short_sentence(self):
        text = (
            "Distributed caching removes repeated database queries across high-traffic regional API gateways. "
            "That saves real money. "
            "Teams still monitor eviction spikes whenever traffic patterns shift after major product launches."
        )
        out = disrupt_sentence_rhythm(text, short_threshold=8)
        self.assertIn("That saves real money.", out)

    def test_offline_analyzer_works_without_cmudict(self):
        sample = (
            "We shipped the patch early on Tuesday morning. "
            "Latency dropped from 240ms to 85ms within ten minutes, and nobody had to page the on-call team."
        )
        stats = analyze(sample)
        self.assertGreater(stats.word_count, 15)
        self.assertGreaterEqual(stats.readability_score, 0.0)
        self.assertLessEqual(stats.readability_score, 100.0)

    def test_best_of_n_rejects_worse_pass2_and_skips_unneeded_grammar_polish(self):
        mock_rewriter = MagicMock(spec=TextRewriter)
        # Pass 1 produces clean, varied human-like prose with concrete numbers
        pass1_human = (
            "We cut API latency by 42% after moving hot user sessions into Redis last March. "
            "That single change helped right away. "
            "Before the migration, checkout pages stalled whenever traffic climbed past 1,200 requests per second, "
            "so the backend crew spent every Friday chasing connection pool timeouts."
        )
        # Pass 2 hallucinates banned AI words and loses numbers
        pass2_robotic = (
            "In today's fast-paced world, organizations leverage robust solutions to foster synergy, "
            "ensuring seamless outcomes across comprehensive operations. Furthermore, it is important to note "
            "that teams utilize transformative paradigms to streamline workflows."
        )
        mock_rewriter.rewrite.return_value = pass1_human
        mock_rewriter._call_llm.return_value = pass2_robotic

        pipeline = StandardHumanizePipeline(rewriter=mock_rewriter)
        res = pipeline.run_standard_chain(
            text=(
                "We reduced API latency by 42% in March by moving hot sessions to Redis. "
                "Previously, checkout pages stalled above 1,200 requests per second."
            ),
            mode=RewriteMode.STANDARD,
            level=RewriteLevel.MODERATE,
            apply_detection_feedback=True,
        )

        # Best-of-N must keep Pass 1 instead of Pass 2's AI-heavy regression
        self.assertIn("42%", res["result"])
        self.assertNotIn("synergy", res["result"].lower())
        self.assertNotIn("furthermore", res["result"].lower())
        self.assertLessEqual(res["ai_report"]["overall_score"], 5)
        # Clean grammar -> grammar_polish should have been skipped
        mock_rewriter.grammar_polish.assert_not_called()

    def test_guarded_grammar_polish_rejects_ai_reinjection(self):
        mock_rewriter = MagicMock(spec=TextRewriter)
        # Draft has 1 minor double-period grammar issue so Step 4 triggers
        draft_with_minor_issue = (
            "Our small support team answered 1,400 tickets in April without adding headcount.. "
            "That felt great. "
            "Most replies took under four minutes because we finally killed three broken intake forms "
            "that used to trap customers in endless loops."
        )
        # Grammar polish tries to re-inject banned AI prose
        corrupted_polish = (
            "In today's fast-paced world, our team leverages robust workflows to foster seamless support, "
            "ensuring comprehensive results across every channel. Furthermore, it is important to note that "
            "this transformative approach streamlines ticket resolution."
        )
        mock_rewriter.rewrite.return_value = draft_with_minor_issue
        mock_rewriter._call_llm.return_value = draft_with_minor_issue
        mock_rewriter.grammar_polish.return_value = corrupted_polish

        pipeline = StandardHumanizePipeline(rewriter=mock_rewriter)
        res = pipeline.run_standard_chain(
            text="Our team answered 1,400 tickets in April. Most replies took under four minutes.",
            mode=RewriteMode.STANDARD,
            level=RewriteLevel.MODERATE,
            apply_detection_feedback=False,
        )

        self.assertNotIn("fast-paced world", res["result"].lower())
        self.assertNotIn("synergy", res["result"].lower())
        self.assertNotIn("furthermore", res["result"].lower())
        self.assertIn("1,400", res["result"])

    def test_human_written_csv_low_false_positive_rate(self):
        csv_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "Human-Written.csv"))
        if not os.path.exists(csv_path):
            self.skipTest("Human-Written.csv not found")

        scores = []
        with open(csv_path, encoding="utf-8") as f:
            for i, row in enumerate(csv.DictReader(f)):
                if i >= 10:
                    break
                txt = row.get("Text", "")
                if txt:
                    scores.append(AICheckEngine.analyze(txt).overall_score)
        avg = sum(scores) / max(1, len(scores))
        self.assertLess(avg, 7.0, f"Human-Written.csv avg AI score too high: {avg:.2f}/27")


if __name__ == "__main__":
    unittest.main()
