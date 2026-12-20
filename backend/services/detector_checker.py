"""
Honest multi-detector check service.

Runs CloakWriter's internal forensic AI-Check (Signals A–I, 0–27) plus any
officially configured & credited external detector APIs (ZeroGPT, GPTZero, Sapling).

Integrity rule:
  Never fabricate checkmarks or percentages for detectors that were not called
  or lack valid API keys/credits. Unconfigured or failing detectors are reported
  explicitly as `unconfigured` or `error` with their exact reason.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from ai_checker import AICheckEngine

logger = logging.getLogger(__name__)

_ZEROGPT_URL = "https://api.zerogpt.com/api/detect/detectText"
_GPTZERO_URL = "https://api.gptzero.me/v2/predict/text"
_SAPLING_URL = "https://api.sapling.ai/api/v1/aidetect"


def _status_from_pct(ai_percent: float) -> str:
    if ai_percent <= 26.0:
        return "pass"
    if ai_percent <= 50.0:
        return "mixed"
    return "fail"


def _check_internal_signals(text: str) -> Dict[str, Any]:
    report = AICheckEngine.analyze(text).to_dict()
    score = int(report.get("overall_score", 0))
    max_score = int(report.get("max_score", 27)) or 27
    ai_pct = round(100.0 * score / max_score, 1)
    verdict = report.get("verdict", "Mixed / Uncertain")
    if verdict == "Human":
        status = "pass"
    elif "Mixed" in verdict:
        status = "mixed"
    else:
        status = "fail"
    return {
        "id": "cloakwriter_signals",
        "name": "CloakWriter Signals",
        "source": "internal",
        "status": status,
        "ai_percent": ai_pct,
        "human_percent": round(100.0 - ai_pct, 1),
        "raw_score": f"{score}/{max_score}",
        "verdict": verdict,
        "reason": f"Signals A–I score: {score}/{max_score} ({verdict})",
    }


def _check_zerogpt(text: str, timeout: float = 15.0) -> Dict[str, Any]:
    api_key = os.getenv("ZEROGPT_API_KEY", "").strip()
    if not api_key:
        return {
            "id": "zerogpt",
            "name": "ZeroGPT",
            "source": "external_api",
            "status": "unconfigured",
            "ai_percent": None,
            "human_percent": None,
            "reason": "ZEROGPT_API_KEY not configured.",
        }
    try:
        resp = httpx.post(
            _ZEROGPT_URL,
            headers={"ApiKey": api_key, "Content-Type": "application/json"},
            json={"input_text": text},
            timeout=timeout,
        )
        body = resp.json()
        if not body.get("success") or not body.get("data"):
            msg = str(body.get("message") or f"API error {body.get('code', resp.status_code)}")
            return {
                "id": "zerogpt",
                "name": "ZeroGPT",
                "source": "external_api",
                "status": "error",
                "ai_percent": None,
                "human_percent": None,
                "reason": msg,
            }
        data = body["data"]
        fake_pct = float(data.get("fakePercentage") or 0.0)
        return {
            "id": "zerogpt",
            "name": "ZeroGPT",
            "source": "external_api",
            "status": _status_from_pct(fake_pct),
            "ai_percent": round(fake_pct, 1),
            "human_percent": round(max(0.0, 100.0 - fake_pct), 1),
            "verdict": data.get("feedback"),
            "reason": f"ZeroGPT API: {round(fake_pct, 1)}% AI",
        }
    except Exception as err:
        logger.info("ZeroGPT check unavailable (%s).", type(err).__name__)
        return {
            "id": "zerogpt",
            "name": "ZeroGPT",
            "source": "external_api",
            "status": "error",
            "ai_percent": None,
            "human_percent": None,
            "reason": f"Request failed ({type(err).__name__}).",
        }


def _check_gptzero(text: str, timeout: float = 15.0) -> Dict[str, Any]:
    api_key = os.getenv("GPTZERO_API_KEY", "").strip()
    if not api_key:
        return {
            "id": "gptzero",
            "name": "GPTZero",
            "source": "external_api",
            "status": "unconfigured",
            "ai_percent": None,
            "human_percent": None,
            "reason": "GPTZERO_API_KEY not configured.",
        }
    try:
        resp = httpx.post(
            _GPTZERO_URL,
            headers={"x-api-key": api_key, "Content-Type": "application/json"},
            json={"document": text},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return {
                "id": "gptzero",
                "name": "GPTZero",
                "source": "external_api",
                "status": "error",
                "ai_percent": None,
                "human_percent": None,
                "reason": f"HTTP {resp.status_code}",
            }
        docs = (resp.json() or {}).get("documents") or []
        if not docs:
            raise ValueError("Empty GPTZero response")
        prob = float(docs[0].get("completely_generated_prob") or 0.0) * 100.0
        return {
            "id": "gptzero",
            "name": "GPTZero",
            "source": "external_api",
            "status": _status_from_pct(prob),
            "ai_percent": round(prob, 1),
            "human_percent": round(max(0.0, 100.0 - prob), 1),
            "verdict": docs[0].get("predicted_class"),
            "reason": f"GPTZero API: {round(prob, 1)}% AI",
        }
    except Exception as err:
        logger.info("GPTZero check unavailable (%s).", type(err).__name__)
        return {
            "id": "gptzero",
            "name": "GPTZero",
            "source": "external_api",
            "status": "error",
            "ai_percent": None,
            "human_percent": None,
            "reason": f"Request failed ({type(err).__name__}).",
        }


def _check_sapling(text: str, timeout: float = 15.0) -> Dict[str, Any]:
    api_key = os.getenv("SAPLING_API_KEY", "").strip()
    if not api_key:
        return {
            "id": "sapling",
            "name": "Sapling",
            "source": "external_api",
            "status": "unconfigured",
            "ai_percent": None,
            "human_percent": None,
            "reason": "SAPLING_API_KEY not configured.",
        }
    try:
        resp = httpx.post(
            _SAPLING_URL,
            json={"key": api_key, "text": text},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return {
                "id": "sapling",
                "name": "Sapling",
                "source": "external_api",
                "status": "error",
                "ai_percent": None,
                "human_percent": None,
                "reason": f"HTTP {resp.status_code}",
            }
        score = float((resp.json() or {}).get("score") or 0.0) * 100.0
        return {
            "id": "sapling",
            "name": "Sapling",
            "source": "external_api",
            "status": _status_from_pct(score),
            "ai_percent": round(score, 1),
            "human_percent": round(max(0.0, 100.0 - score), 1),
            "reason": f"Sapling API: {round(score, 1)}% AI",
        }
    except Exception as err:
        logger.info("Sapling check unavailable (%s).", type(err).__name__)
        return {
            "id": "sapling",
            "name": "Sapling",
            "source": "external_api",
            "status": "error",
            "ai_percent": None,
            "human_percent": None,
            "reason": f"Request failed ({type(err).__name__}).",
        }


def _unconfigured_slot(det_id: str, name: str, reason: str = "Official API key not configured.") -> Dict[str, Any]:
    return {
        "id": det_id,
        "name": name,
        "source": "external_api",
        "status": "unconfigured",
        "ai_percent": None,
        "human_percent": None,
        "reason": reason,
    }


def run_detector_checks(text: str, include_external: bool = False) -> Dict[str, Any]:
    """
    Execute internal forensic Signals A–I and, when include_external=True,
    any officially configured external detector APIs. Never fabricates results.
    """
    internal = _check_internal_signals(text)
    detectors: List[Dict[str, Any]] = [internal]

    if include_external:
        detectors.extend([
            _check_gptzero(text),
            _check_zerogpt(text),
            _check_sapling(text),
        ])
    else:
        detectors.extend([
            _unconfigured_slot(
                "gptzero", "GPTZero",
                "Run Live Check to query API." if os.getenv("GPTZERO_API_KEY", "").strip() else "GPTZERO_API_KEY not configured.",
            ),
            _unconfigured_slot(
                "zerogpt", "ZeroGPT",
                "Run Live Check to query API." if os.getenv("ZEROGPT_API_KEY", "").strip() else "ZEROGPT_API_KEY not configured.",
            ),
            _unconfigured_slot(
                "sapling", "Sapling",
                "Run Live Check to query API." if os.getenv("SAPLING_API_KEY", "").strip() else "SAPLING_API_KEY not configured.",
            ),
        ])

    detectors.extend([
        _unconfigured_slot("copyleaks", "Copyleaks", "COPYLEAKS_API_KEY not configured."),
        _unconfigured_slot("crossplag", "Crossplag", "No official API key configured."),
        _unconfigured_slot("writer", "Writer", "No official API key configured."),
        _unconfigured_slot("brandwell", "BrandWell", "No official API key configured."),
    ])

    executed = [d for d in detectors if d["status"] in ("pass", "mixed", "fail") and d["ai_percent"] is not None]
    external_executed = [d for d in executed if d["source"] == "external_api"]

    if executed:
        overall_ai_pct = round(sum(float(d["ai_percent"]) for d in executed) / len(executed), 1)
    else:
        overall_ai_pct = 0.0

    statuses = [d["status"] for d in executed]
    all_passed = bool(statuses) and all(s == "pass" for s in statuses)
    if all_passed:
        overall_status = "pass"
        summary_label = "The content appears to be human-written (based on executed checks)."
    elif "fail" in statuses:
        overall_status = "fail"
        summary_label = "AI-like signals were detected. Try another humanize pass."
    else:
        overall_status = "mixed"
        summary_label = "Mixed signals detected. Review wording or retry humanizing."

    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "overall_ai_percent": overall_ai_pct,
        "overall_human_percent": round(max(0.0, 100.0 - overall_ai_pct), 1),
        "overall_status": overall_status,
        "all_passed": all_passed,
        "summary_label": summary_label,
        "executed_count": len(executed),
        "external_executed_count": len(external_executed),
        "detectors": detectors,
    }
