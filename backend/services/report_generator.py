"""Report generator for JSON and CSV exports of the 4-stage analysis."""

from __future__ import annotations

import csv
import io
import json
from typing import Any, Dict


def export_analysis_json(report: Dict[str, Any]) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False)


def export_analysis_csv(report: Dict[str, Any]) -> str:
    """Export sentence-level analysis and summary metrics as CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)

    # Summary section
    writer.writerow(["Section", "Metric", "Value"])
    assess = report.get("assessment") or {}
    for k, v in assess.items():
        writer.writerow(["Assessment", k, v])

    macro = report.get("macro") or {}
    for k in ("word_count", "sentence_count", "paragraph_count", "readability_score", "vocabulary_diversity", "document_coherence"):
        writer.writerow(["Macro", k, macro.get(k)])

    writer.writerow([])
    writer.writerow(["Sentence ID", "Words", "Complexity", "Status", "Grammar Issues", "Readability Issues", "Clarity Suggestions", "Text"])
    for s in report.get("sentences") or []:
        writer.writerow([
            s.get("sentence_id"),
            s.get("word_count"),
            s.get("sentence_complexity"),
            s.get("status"),
            "; ".join(s.get("grammar_issues") or []),
            "; ".join(s.get("readability_issues") or []),
            "; ".join(s.get("clarity_suggestions") or []),
            s.get("original_sentence"),
        ])

    return buf.getvalue()
