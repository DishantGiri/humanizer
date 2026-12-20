"""Exercise the rewrite endpoint with isolated provider and cache boundaries."""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import app
from rewriter import RewriteError


class TestRewriteQualityAPI(unittest.TestCase):
    text = (
        "Project update\n\n"
        "It is important to note that we conducted a review of the files prior to launch. "
        "Furthermore, we utilized the results in order to make a decision.\n\n"
        "The team might not ship all 12 orders by Friday. "
        "Nora wrote, “We need more time.”"
    )

    def setUp(self):
        self.client = TestClient(app)
        self.enterContext(patch("routes.rewrite.is_rate_limited", return_value=False))
        self.store = self.enterContext(patch("routes.rewrite.set_cached_rewrite"))
        self.cache = self.enterContext(patch("routes.rewrite.get_cached_rewrite", return_value=None))

    @patch("rewriter.TextRewriter.rewrite", side_effect=RewriteError("offline"))
    def test_offline_result_and_metrics(self, mock_rewrite):
        response = self.client.post("/api/rewrite", json={"text": self.text})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["rewritten"], (
            "Project update\n\nWe reviewed the files before launch. We used the results to decide.\n\n"
            "The team might not ship all 12 orders by Friday. Nora wrote, “We need more time.”"
        ))
        self.assertGreater(data["rewritten_stats"]["readability_score"],
                           data["original_stats"]["readability_score"])
        self.assertTrue(data["meaning_preserved"])
        self.assertNotIn("Factual accuracy preserved", data["meaning_reason"])
        mock_rewrite.assert_called_once()
        self.assertIn("local editing", data["editing_note"])
        self.store.assert_not_called()

    def test_changed_figure_cannot_receive_positive_meaning_report(self):
        self.cache.return_value = self.text.replace("12 orders", "21 orders")
        data = self.client.post("/api/rewrite", json={"text": self.text}).json()
        self.assertFalse(data["meaning_preserved"])
        self.assertIn("number", data["meaning_reason"])
        self.assertEqual(data["rewritten"], self.text)
        self.store.assert_not_called()

    @patch("routes.rewrite.execute_query")
    @patch("routes.rewrite.fetch_one", return_value={"cnt": 0})
    @patch("routes.rewrite.get_optional_user_from_token")
    def test_no_charge_for_unchanged_text(self, user, count, execute):
        user.return_value.plan = "free"
        self.cache.return_value = self.text
        data = self.client.post("/api/rewrite", json={"text": self.text}).json()
        self.assertIn("No wording changed", data["editing_note"])
        execute.assert_not_called()
        self.store.assert_not_called()

    @patch("rewriter.TextRewriter._call_llm")
    def test_clean_draft_needs_only_one_generation(self, generate):
        generate.return_value = (
            "We checked the files before launch. We used the results of that review to decide.\n\n"
            "The team might not ship all 12 orders by Friday. Nora wrote, “We need more time.”"
        )
        data = self.client.post("/api/rewrite", json={"text": self.text}).json()
        self.assertIn("We checked the files", data["rewritten"])
        self.assertFalse(data["editing_note"])
        self.store.assert_called_once()
        generate.assert_called_once()
