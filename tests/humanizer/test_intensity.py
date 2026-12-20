"""Tests verifying all 4 intensity levels (Light, Balanced, Advanced, Ultra)."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from config import RewriteLevel, RewriteMode
from humanize_pipeline import StandardHumanizePipeline
from prompts.cloakwriter_prompts import get_recommended_temperature

LEVELS = [
    (RewriteLevel.LIGHT, "light"),
    (RewriteLevel.MODERATE, "moderate"),
    (RewriteLevel.HEAVY, "heavy"),
    (RewriteLevel.ULTRA, "ultra"),
]

DATASET = json.loads((Path(__file__).parent / "test_dataset.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("level,name", LEVELS)
def test_intensity_level_reaches_llm_and_scales_temperature(level, name):
    sample = DATASET["documents"][1]["text"]
    with patch("rewriter.TextRewriter._call_llm", return_value=sample) as mock_llm:
        pipeline = StandardHumanizePipeline()
        pipeline.process(sample, mode=RewriteMode.NATURAL, level=level)
    assert mock_llm.called
    user_payload = mock_llm.call_args_list[0].args[1]
    assert f'"intensity": "{name}"' in user_payload
    assert mock_llm.call_args_list[0].kwargs["temperature"] == get_recommended_temperature("natural", level)


def test_temperature_increases_with_intensity_across_all_modes():
    for mode in ("standard", "fluency", "natural", "professional", "academic", "creative"):
        temps = [get_recommended_temperature(mode, lvl) for lvl in (1, 2, 3, 4)]
        assert temps == sorted(temps)
        assert temps[0] < temps[-1]
