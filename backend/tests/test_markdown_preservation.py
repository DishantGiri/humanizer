"""
Unit and integration tests for Markdown detection, structural preservation,
verbatim headings (H1-H6) & tables, inline code/link protection, and /api/rewrite.
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient

from app import app
from config import RewriteLevel, RewriteMode
from humanize_pipeline import StandardHumanizePipeline
from markdown_handler import (
    has_markdown_syntax,
    humanize_markdown_document,
    parse_markdown_blocks,
    protect_inline_markdown,
    restore_inline_markdown,
)


SAMPLE_MARKDOWN_DOC = """# Product Architecture Overview

This paragraph explains how the service routes incoming traffic across regional edge nodes and maintains low latency during peak traffic hours.

## Core System Metrics

| Component | Latency Target | Availability | Owner |
| :--- | :---: | ---: | :--- |
| Gateway Proxy | 12 ms | 99.99% | Platform |
| Rewrite Worker | 180 ms | 99.95% | ML Core |

### Security Controls

- **Authentication:** Every API client presents a signed bearer token before accessing protected endpoints in production.
- Check the [security handbook](https://example.com/docs/security) and verify `TOKEN_TTL` in configuration.

> Existing operational runbooks should be reviewed before deploying major cluster upgrades.

```python
def keep_me_exact():
    return "H1 H2 H3 table untouched"
```
"""


class TestMarkdownHandler(unittest.TestCase):
    def test_has_markdown_syntax_detection(self):
        self.assertTrue(has_markdown_syntax("# Heading One\n\nSome paragraph text here."))
        self.assertTrue(has_markdown_syntax("## Subheading\n\nMore details follow here."))
        self.assertTrue(has_markdown_syntax("### Detail Header\n\nText."))
        self.assertTrue(
            has_markdown_syntax("| Name | Score |\n| --- | --- |\n| Alpha | 95 |")
        )
        self.assertTrue(has_markdown_syntax("```js\nconsole.log('hi');\n```"))
        self.assertTrue(has_markdown_syntax("Use **bold** and `inline_code` here."))
        self.assertTrue(has_markdown_syntax("Read [the guide](https://example.com/guide)."))
        self.assertTrue(has_markdown_syntax("- First bullet item\n- Second bullet item"))

        plain = (
            "This is a completely ordinary paragraph of plain text. "
            "It mentions percentages like 45% and uses normal commas and periods, "
            "without headings, tables, or markdown formatting markers."
        )
        self.assertFalse(has_markdown_syntax(plain))
        self.assertFalse(has_markdown_syntax(""))

    def test_lossless_block_parsing(self):
        blocks = parse_markdown_blocks(SAMPLE_MARKDOWN_DOC)
        reconstructed = "\n".join(b["raw"] for b in blocks)
        self.assertEqual(reconstructed, SAMPLE_MARKDOWN_DOC.replace("\r\n", "\n"))

        protected_types = [b["type"] for b in blocks if b["protected"]]
        self.assertIn("heading", protected_types)
        self.assertIn("table", protected_types)
        self.assertIn("code_block", protected_types)

    def test_headings_tables_and_code_preserved_verbatim(self):
        seen_chunks = []

        def fake_humanizer(chunk: str) -> str:
            seen_chunks.append(chunk)
            return f"Rewritten version of: {chunk}"

        output = humanize_markdown_document(SAMPLE_MARKDOWN_DOC, fake_humanizer)

        # H1, H2, H3 headings must appear byte-for-byte unchanged
        self.assertIn("# Product Architecture Overview", output)
        self.assertIn("## Core System Metrics", output)
        self.assertIn("### Security Controls", output)

        # Table header, delimiter, and rows must appear byte-for-byte unchanged
        expected_table = (
            "| Component | Latency Target | Availability | Owner |\n"
            "| :--- | :---: | ---: | :--- |\n"
            "| Gateway Proxy | 12 ms | 99.99% | Platform |\n"
            "| Rewrite Worker | 180 ms | 99.95% | ML Core |"
        )
        self.assertIn(expected_table, output)

        # Fenced code block must remain intact
        self.assertIn('```python\ndef keep_me_exact():\n    return "H1 H2 H3 table untouched"\n```', output)

        # Verify no heading or table row was ever passed to the humanizer callback
        joined_chunks = "\n".join(seen_chunks)
        self.assertNotIn("Product Architecture Overview", joined_chunks)
        self.assertNotIn("Core System Metrics", joined_chunks)
        self.assertNotIn("Security Controls", joined_chunks)
        self.assertNotIn("Gateway Proxy", joined_chunks)

        # Inline code, link URL, bold key, list markers, and blockquote prefix are preserved
        self.assertIn("https://example.com/docs/security", output)
        self.assertIn("`TOKEN_TTL`", output)
        self.assertIn("- **Authentication:** Rewritten version of:", output)
        self.assertIn("> Rewritten version of:", output)

    def test_inline_protect_and_restore_case_insensitive(self):
        src = "Call `computeHash()` via [docs](https://example.com/a_b) and ![logo](https://example.com/i.png)."
        protected, mapping = protect_inline_markdown(src)
        self.assertNotIn("computeHash", protected)
        self.assertNotIn("https://example.com/a_b", protected)
        # Simulate LLM lowercasing placeholder tokens
        lowercased = protected.lower()
        restored = restore_inline_markdown(lowercased, mapping)
        self.assertIn("`computeHash()`", restored)
        self.assertIn("https://example.com/a_b", restored)
        self.assertIn("![logo](https://example.com/i.png)", restored)


class TestPipelineMarkdownIntegration(unittest.TestCase):
    def test_pipeline_process_preserves_markdown_headings_tables_and_bold(self):
        mock_rewriter = MagicMock()

        def rewrite_side_effect(text, mode, level, preserve_markdown=False):
            return (
                "Traffic flows across regional edge nodes and keeps response times low during busy hours "
                "with **reliable** routing."
            )

        def call_llm_side_effect(system_prompt, user_prompt, **kwargs):
            return (
                "Traffic moves through regional edge servers so latency stays low when demand spikes, "
                "keeping **reliable** routing intact."
            )

        mock_rewriter.rewrite.side_effect = rewrite_side_effect
        mock_rewriter._call_llm.side_effect = call_llm_side_effect
        mock_rewriter.grammar_polish.return_value = ""

        pipeline = StandardHumanizePipeline(rewriter=mock_rewriter)

        doc = (
            "# System Overview\n\n"
            "## Regional Edge Routing\n\n"
            "The system routes incoming traffic across regional edge nodes and maintains **low latency** "
            "during peak traffic periods every single day.\n\n"
            "### Metrics Table\n\n"
            "| Metric | Value |\n"
            "| --- | --- |\n"
            "| P99 | 45 ms |\n"
        )

        result = pipeline.process(
            doc,
            mode=RewriteMode.STANDARD,
            level=RewriteLevel.MODERATE,
            preserve_markdown=True,
        )

        self.assertIn("# System Overview", result)
        self.assertIn("## Regional Edge Routing", result)
        self.assertIn("### Metrics Table", result)
        self.assertIn("| Metric | Value |\n| --- | --- |\n| P99 | 45 ms |", result)
        self.assertIn("**reliable**", result)
        self.assertNotIn("The system routes incoming traffic across regional edge nodes", result)


class TestRewriteEndpointMarkdown(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_api_rewrite_auto_detects_and_preserves_markdown(self):
        fake_pipeline = MagicMock()

        def fake_process(target_text, mode, level, target_lang="en", preserve_markdown=False,
                         settings=None, notes=None):
            return humanize_markdown_document(
                target_text,
                lambda chunk: (
                    "Teams ship changes faster when automated checks run before deployment, "
                    "while keeping production reliable every day."
                ),
            )

        fake_pipeline.process.side_effect = fake_process

        markdown_payload = (
            "# Deployment Guide\n\n"
            "## Pre-Release Checklist\n\n"
            "Engineering teams utilize comprehensive automated verification pipelines prior to "
            "production deployment to ensure maximum reliability and robustness across all services "
            "operating in multiple cloud environments around the globe.\n\n"
            "### Release Targets\n\n"
            "| Environment | Branch | Approval |\n"
            "| --- | --- | --- |\n"
            "| Staging | develop | Auto |\n"
            "| Production | main | Manual |\n"
        )

        with patch("routes.rewrite.get_standard_pipeline", return_value=fake_pipeline), \
             patch("routes.rewrite.get_cached_rewrite", return_value=None), \
             patch("routes.rewrite.set_cached_rewrite"):
            res = self.client.post(
                "/api/rewrite",
                json={"text": markdown_payload, "mode": "standard", "level": 2},
            )

        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["is_markdown"])
        rewritten = data["rewritten"]
        self.assertIn("# Deployment Guide", rewritten)
        self.assertIn("## Pre-Release Checklist", rewritten)
        self.assertIn("### Release Targets", rewritten)
        self.assertIn(
            "| Environment | Branch | Approval |\n| --- | --- | --- |\n| Staging | develop | Auto |\n| Production | main | Manual |",
            rewritten,
        )
        self.assertIn("Teams ship changes faster", rewritten)
        fake_pipeline.process.assert_called_once()
        self.assertTrue(fake_pipeline.process.call_args.kwargs.get("preserve_markdown"))

    def test_api_rewrite_plain_text_sets_is_markdown_false(self):
        fake_pipeline = MagicMock()
        fake_pipeline.process.return_value = (
            "Engineers build fast tools every morning, and they test small changes locally before pushing updates "
            "to shared staging servers so users rarely hit bugs during normal traffic."
        )

        plain_payload = (
            "Software engineers consistently leverage modern development tooling to construct scalable web "
            "applications across distributed cloud clusters while maintaining high throughput, reliability, "
            "and maintainability for enterprise customers across numerous global markets during daily "
            "production operations and routine maintenance windows around every region."
        )

        with patch("routes.rewrite.get_standard_pipeline", return_value=fake_pipeline), \
             patch("routes.rewrite.get_cached_rewrite", return_value=None), \
             patch("routes.rewrite.set_cached_rewrite"):
            res = self.client.post(
                "/api/rewrite",
                json={"text": plain_payload, "mode": "standard", "level": 2},
            )

        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertFalse(data["is_markdown"])
        self.assertFalse(fake_pipeline.process.call_args.kwargs.get("preserve_markdown"))

    def test_api_parse_file_accepts_markdown_extension(self):
        md_bytes = b"# Notes\n\nSome markdown notes for upload verification test."
        res = self.client.post(
            "/api/parse-file",
            files={"file": ("notes.markdown", md_bytes, "text/markdown")},
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["filename"], "notes.markdown")
        self.assertIn("# Notes", data["text"])


if __name__ == "__main__":
    unittest.main()
