"""Readability and source preservation with deterministic model responses."""

import csv
from pathlib import Path
import unittest
from unittest.mock import Mock

from config import RewriteLevel
from humanizer import humanize, extract_final_output
from humanize_pipeline import StandardHumanizePipeline
from markdown_handler import humanize_markdown_document
from prompts import is_question_text
from rewrite_quality import consistency_issue, candidate_issue
from rewriter import RewriteError, TextRewriter


class TestPlainLanguage(unittest.TestCase):
    def setUp(self):
        self.model = Mock(spec=TextRewriter)
        self.model.rewrite.side_effect = RewriteError("offline")
        self.pipeline = StandardHumanizePipeline(self.model)

    def test_plain_words_and_paragraphs_offline(self):
        source = ("It is important to note that we conducted a review of the files prior to launch.\n\n"
                  "Furthermore, we utilized the results in order to make a decision.")
        self.assertEqual(self.pipeline.process(source),
                         "We reviewed the files before launch.\n\nWe used the results to decide.")
        self.model._call_llm.assert_not_called()

    def test_technical_language_and_citations(self):
        text = ('Dr. Khan measured the change with respect to time (2025). She wrote, '
                '“We utilized 12 samples.” I need to check the raw data [14].')
        self.assertEqual(humanize(text), text)
        self.assertEqual(extract_final_output(text), text)
        self.assertEqual(extract_final_output("I need to check this (13).\n\nI will call."),
                         "I need to check this (13).\n\nI will call.")
        self.assertEqual(extract_final_output("<think>unclosed response"), "")

    def test_clear_prose_and_questions(self):
        source = "It rained. We waited. Then we took the bus. Was it worth it?"
        self.assertFalse(is_question_text(source))
        self.assertEqual(self.pipeline.process(source), source)
        self.assertEqual(humanize("They are. We are ready.", mode="natural"), "They are. We're ready.")
        self.assertEqual(humanize("We are ready.", mode="academic"), "We are ready.")

    def test_split_long_sentence_at_independent_clause(self):
        text = ("We read every note from the support team before the meeting on Monday morning, "
                "and we sent a copy of the final report to everyone who attended the call on Monday afternoon.")
        self.assertIn("morning. We sent", self.pipeline.process(text))
        self.assertEqual(self.pipeline.process("If " + text), "If " + text)

    def test_break_dense_text_without_splitting_sentences(self):
        source = " ".join(["Our team reads the support notes every morning before the daily meeting."] * 12)
        result = self.pipeline.process(source)
        self.assertIn(".\n\nOur", result)
        self.assertEqual(result.replace("\n\n", " "), source)
        self.assertEqual(self.pipeline.process(source, level=RewriteLevel.LIGHT), source)

    def test_reject_drift_on_both_passes(self):
        source = "We might not ship 1,200 units to Bristol by Monday. Can we check the order?"
        for old, new in (("1,200", "120"), ("might ", ""), ("not ", ""), ("Monday", "Friday"),
                         ("Bristol", "Boston"), ("Can we check the order?", "The order is fine.")):
            self.model.rewrite.side_effect = None
            self.model.rewrite.return_value = self.model._call_llm.return_value = source.replace(old, new)
            with self.subTest(change=old):
                self.assertEqual(self.pipeline.process(source), source)

    def test_incomplete_repeated_and_unrelated_rewrites(self):
        text = "We checked the files. The receipts were missing."
        for draft in ("We checked the files. The receipts were", "We checked the files. We checked the files.",
                      "The birds flew away. Everyone went back inside.", "We checked the files."):
            self.assertIsNotNone(candidate_issue(text, draft))
        for old, new in (("15%", "15"), ("$15", "€15"), ("15 kg", "15 mg"), ("-15", "15"),
                         ('"fine"', '"good"'), ("https://one.org", "https://two.org")):
            self.assertIsNotNone(consistency_issue(f"We found {old}.", f"We found {new}."))

    def test_names_quantities_and_direction(self):
        source = "Nora checked the totals. Sales rose by 12% in three weeks."
        for old, new in (("Nora", "Ben"), ("rose", "fell"), ("three", "five")):
            self.assertIsNotNone(candidate_issue(source, source.replace(old, new)))
        self.assertIsNone(candidate_issue(source, source.replace("rose", "increased")))

    def test_preserve_good_paragraph_when_other_draft_drops_a_fact(self):
        source = "The team checked the files before lunch.\n\nWe sent 12 copies to Bristol."
        self.model.rewrite.side_effect = None
        self.model.rewrite.return_value = "Before lunch, the team checked the files.\n\nWe sent 11 copies to Bristol."
        self.model._call_llm.return_value = "The team checked the files."
        result = self.pipeline.process(source)
        self.assertEqual(result, "Before lunch, the team checked the files.\n\nWe sent 12 copies to Bristol.")
        self.assertIn(source, self.model._call_llm.call_args.args[1])

    def test_keep_best_draft_despite_wordy_review(self):
        source = "The report contains a list of changes to the timetable."
        self.model.rewrite.side_effect = None
        self.model.rewrite.return_value = "The report lists the timetable changes."
        self.model._call_llm.return_value = "The report contains an extraordinarily detailed list of changes to the timetable."
        self.assertEqual(self.pipeline.process(source), "The report lists the timetable changes.")

    def test_markdown_placeholders_cannot_be_dropped_or_duplicated(self):
        text = "Read [the guide](https://example.com) before making changes."
        for replacement in ("", "MDTOK0X MDTOK0X", "MDTOK1X"):
            result = humanize_markdown_document(text, lambda s: s.replace("MDTOK0X", replacement))
            self.assertEqual(result, text)

    def test_offline_samples_keep_literals_dates_and_numbers(self):
        root = Path(__file__).resolve().parents[2]
        for name, key in (("AI_Generated.csv", "Generated"), ("Human-Written.csv", "Text")):
            with (root / name).open(encoding="utf-8") as samples:
                for i, row in enumerate(csv.DictReader(samples)):
                    source = row[key].strip()
                    with self.subTest(dataset=name, index=i):
                        result = self.pipeline.process(source)
                        self.assertIsNone(consistency_issue(source, result))
                        self.assertTrue(result.strip())


if __name__ == "__main__":
    unittest.main()
