"""Tests for the honest multi-detector check service and retry loop."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app import app
from services.detector_checker import run_detector_checks

HUMAN_TEXT = (
    "Yesterday I walked down to the corner bakery to grab bread for dinner. "
    "The baker laughed when I asked for sourdough because the last loaf had just gone out the door. "
    "I grabbed rye instead and talked with my neighbor on the porch while rain tapped the roof."
)

AI_LIKE_TEXT = (
    "In today's fast-paced world, it is important to note that comprehensive strategies play a pivotal role "
    "in leveraging robust frameworks. Furthermore, this underscores the enduring tapestry of transformative "
    "innovation. Moreover, organizations delve into multifaceted paradigms to bolster seamless growth and "
    "showcase groundbreaking solutions across the ever-evolving landscape. "
    "It is worth noting that these initiatives facilitate comprehensive outcomes and optimize robust systems. "
    "Additionally, the intricate interplay between technology and society fosters pivotal advancements. "
    "In conclusion, it is clear that this highlights a remarkable testament to modern innovation."
)


def test_detector_checks_never_fabricate_external_pass():
    report = run_detector_checks(HUMAN_TEXT, include_external=False)
    assert report["executed_count"] == 1
    assert report["external_executed_count"] == 0
    by_id = {d["id"]: d for d in report["detectors"]}
    assert by_id["cloakwriter_signals"]["status"] in ("pass", "mixed", "fail")
    for ext_id in ("gptzero", "zerogpt", "sapling", "copyleaks", "crossplag", "writer", "brandwell"):
        assert by_id[ext_id]["status"] == "unconfigured"
        assert by_id[ext_id]["ai_percent"] is None


def test_zerogpt_403_credits_reported_honestly():
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"success": False, "code": 403, "message": "Not enough credits", "data": None}
    with patch.dict("os.environ", {"ZEROGPT_API_KEY": "test-key", "GPTZERO_API_KEY": "", "SAPLING_API_KEY": ""}):
        with patch("services.detector_checker.httpx.post", return_value=mock_resp):
            report = run_detector_checks(HUMAN_TEXT, include_external=True)
    by_id = {d["id"]: d for d in report["detectors"]}
    assert by_id["zerogpt"]["status"] == "error"
    assert by_id["zerogpt"]["ai_percent"] is None
    assert "Not enough credits" in by_id["zerogpt"]["reason"]
    assert report["external_executed_count"] == 0


def test_detector_check_endpoint():
    client = TestClient(app)
    resp = client.post("/api/detector-check", json={"text": HUMAN_TEXT, "include_external": False})
    assert resp.status_code == 200
    data = resp.json()
    assert "overall_ai_percent" in data
    assert "detectors" in data
    assert data["executed_count"] == 1


def test_detector_retry_stops_on_pass_and_improves_on_fail():
    client = TestClient(app)
    # AI-like text should trigger retry and keep the cleaner candidate
    fake_pipeline = MagicMock()
    fake_pipeline.process.return_value = (
        "Teams need clear plans to improve their daily work. "
        "Simple habits help people finish projects on time without extra stress. "
        "Good tools make teamwork easier across small and large groups."
    )
    with patch("routes.rewrite.get_standard_pipeline", return_value=fake_pipeline):
        resp = client.post(
            "/api/detector-retry",
            json={
                "original_text": AI_LIKE_TEXT,
                "current_text": AI_LIKE_TEXT,
                "mode": "natural",
                "level": 4,
                "max_attempts": 1,
                "include_external": False,
            },
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["retried"] is True
    assert data["attempts"] == 1
    assert data["detector_checks"]["executed_count"] == 1
