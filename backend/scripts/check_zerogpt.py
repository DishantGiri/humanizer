"""
Official ZeroGPT API checker for before/after humanization benchmarking.

Reads ZEROGPT_API_KEY from the environment (never hardcode keys in source code).
Sends documents to https://api.zerogpt.com/api/detect/detectText using the
official `ApiKey` header and saves separate per-detector results to JSON/CSV.

Usage:
    ZEROGPT_API_KEY=... python backend/scripts/check_zerogpt.py
    ZEROGPT_API_KEY=... python backend/scripts/check_zerogpt.py --input reports/live-humanize-samples.json
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_INPUT = REPO_ROOT / "reports" / "live-humanize-samples.json"
REPORTS_DIR = REPO_ROOT / "reports"
ZEROGPT_URL = "https://api.zerogpt.com/api/detect/detectText"


def detect_text(api_key: str, text: str, timeout: float = 30.0) -> Dict[str, Any]:
    headers = {"ApiKey": api_key, "Content-Type": "application/json"}
    resp = httpx.post(ZEROGPT_URL, headers=headers, json={"input_text": text}, timeout=timeout)
    body = resp.json()
    return {"http_status": resp.status_code, "body": body}


def _summarize_response(res: Dict[str, Any]) -> Dict[str, Any]:
    body = res.get("body") or {}
    if not body.get("success") or not body.get("data"):
        return {
            "status": "ERROR",
            "api_code": body.get("code", res.get("http_status")),
            "message": body.get("message", "Unknown API error"),
            "fake_percentage": None,
            "human_percentage": None,
            "ai_words": None,
            "text_words": None,
            "feedback": None,
        }
    d = body["data"]
    fake_pct = d.get("fakePercentage")
    is_human = d.get("isHuman")
    return {
        "status": "OK",
        "api_code": body.get("code", 200),
        "message": body.get("message", "ok"),
        "fake_percentage": fake_pct,
        "human_percentage": is_human if is_human is not None else (round(100.0 - float(fake_pct), 2) if fake_pct is not None else None),
        "ai_words": d.get("aiWords"),
        "text_words": d.get("textWords"),
        "feedback": d.get("feedback"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark saved samples via the official ZeroGPT API.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="JSON file containing sample records.")
    parser.add_argument("--limit", type=int, default=0, help="Limit number of samples (0 = all).")
    args = parser.parse_args()

    api_key = os.getenv("ZEROGPT_API_KEY", "").strip()
    if not api_key:
        print("Error: set ZEROGPT_API_KEY in your environment before running this script.", file=sys.stderr)
        sys.exit(2)

    samples: List[Dict[str, Any]] = json.loads(args.input.read_text(encoding="utf-8"))
    if args.limit > 0:
        samples = samples[: args.limit]

    now = datetime.now(timezone.utc).isoformat()
    results: List[Dict[str, Any]] = []
    aborted_reason: str | None = None

    for sample in samples:
        name = sample.get("name", "unnamed")
        orig = (sample.get("original_text") or "").strip()
        rew = (sample.get("rewritten_text") or "").strip()
        if not orig or not rew:
            continue

        orig_summary = _summarize_response(detect_text(api_key, orig))
        if orig_summary["status"] == "ERROR" and orig_summary["api_code"] in (401, 403):
            aborted_reason = f"ZeroGPT API returned {orig_summary['api_code']}: {orig_summary['message']}"
            results.append({
                "detector": "ZeroGPT",
                "sample": name,
                "scan_date": now,
                "mode": sample.get("mode"),
                "level": sample.get("level"),
                "original": orig_summary,
                "rewritten": None,
            })
            break

        rew_summary = _summarize_response(detect_text(api_key, rew))
        results.append({
            "detector": "ZeroGPT",
            "sample": name,
            "scan_date": now,
            "mode": sample.get("mode"),
            "level": sample.get("level"),
            "original": orig_summary,
            "rewritten": rew_summary,
        })
        print(
            f"{name}: before fake={orig_summary['fake_percentage']}% | "
            f"after fake={rew_summary['fake_percentage']}% (human={rew_summary['human_percentage']}%)"
        )

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out_json = REPORTS_DIR / "zerogpt-results.json"
    out_csv = REPORTS_DIR / "zerogpt-results.csv"

    payload = {
        "detector": "ZeroGPT",
        "endpoint": ZEROGPT_URL,
        "scan_date": now,
        "aborted_reason": aborted_reason,
        "results": results,
    }
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    with out_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "detector", "sample", "scan_date", "mode", "level",
                "orig_status", "orig_fake_pct", "orig_human_pct",
                "rew_status", "rew_fake_pct", "rew_human_pct", "note",
            ],
        )
        writer.writeheader()
        for r in results:
            o = r["original"] or {}
            w = r["rewritten"] or {}
            writer.writerow({
                "detector": "ZeroGPT",
                "sample": r["sample"],
                "scan_date": r["scan_date"],
                "mode": r["mode"],
                "level": r["level"],
                "orig_status": o.get("status"),
                "orig_fake_pct": o.get("fake_percentage"),
                "orig_human_pct": o.get("human_percentage"),
                "rew_status": w.get("status"),
                "rew_fake_pct": w.get("fake_percentage"),
                "rew_human_pct": w.get("human_percentage"),
                "note": aborted_reason or o.get("message") or "",
            })

    print(f"Wrote {out_json} and {out_csv}")
    if aborted_reason:
        print(f"Stopped early: {aborted_reason}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
