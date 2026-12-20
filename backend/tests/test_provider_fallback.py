"""Provider failures must leave room for another model in the document budget."""

import unittest
from unittest.mock import patch

import httpx
from groq import RateLimitError

from rewriter import RewriteError, TextRewriter, generation_budget


class TestProviderFallback(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("rewriter.GROQ_API_KEYS", ["first", "second"]))
        self.enterContext(patch("rewriter.GEMINI_API_KEYS", ["google"]))
        self.enterContext(patch("rewriter.OPENROUTER_API_KEY", ""))
        self.model = TextRewriter()
        self.model.groq_model = "primary"
        self.model.groq_fallback = "secondary"
        self.post = self.enterContext(patch("rewriter.httpx.post"))
        self.request = httpx.Request("POST", "https://example.com/")
        self.post.return_value = httpx.Response(200, request=self.request, json={
            "candidates": [{"finishReason": "STOP", "content": {"parts": [
                {"thought": True, "text": "private"}, {"text": "A complete edit."}
            ]}}]
        })

    @patch("rewriter.Groq")
    def test_rate_limited_models_leave_one_attempt_for_gemini(self, groq):
        chat = groq.return_value.chat.completions.create
        response = httpx.Response(429, request=self.request, headers={"retry-after": "30"})
        chat.side_effect = RateLimitError("busy", response=response, body=None)
        with patch("rewriter.time.monotonic", return_value=100), generation_budget():
            self.assertEqual(self.model._call_llm("rules", "source"), "A complete edit.")
            self.assertEqual([c.kwargs["model"] for c in chat.call_args_list], ["primary", "secondary"])
            self.assertEqual(self.post.call_args.kwargs["headers"]["x-goog-api-key"], "google")
            with self.assertRaises(RewriteError):
                self.model._call_llm("rules", "review")
            self.post.assert_called_once()
        with patch("rewriter.time.monotonic", return_value=120), generation_budget():
            self.model._call_llm("rules", "another document")
            self.assertEqual(chat.call_count, 2)
        with patch("rewriter.time.monotonic", return_value=131), generation_budget():
            self.model._call_llm("rules", "after cooldown")
            self.assertEqual(chat.call_count, 4)

    def test_gemini_rejects_incomplete_and_blocked_replies(self):
        for payload in ({}, {"candidates": []}, {"candidates": [{"finishReason": "MAX_TOKENS",
                        "content": {"parts": [{"text": "Incomplete"}]}}]}):
            with self.subTest(response=payload):
                self.post.return_value = httpx.Response(200, request=self.request, json=payload)
                with self.assertRaises(RewriteError):
                    self.model._call_gemini("rules", "source")
