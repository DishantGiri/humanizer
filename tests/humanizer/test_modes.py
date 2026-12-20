"""Tests verifying all 6 writing modes reach the backend pipeline and prompt payload."""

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

MODES = [
    RewriteMode.STANDARD,
    RewriteMode.FLUENCY,
    RewriteMode.NATURAL,
    RewriteMode.PROFESSIONAL,
    RewriteMode.ACADEMIC,
    RewriteMode.CREATIVE,
]

DATASET = json.loads((Path(__file__).parent / "test_dataset.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("mode", MODES)
def test_mode_reaches_llm_prompt_and_temperature(mode):
    sample = DATASET["documents"][0]["text"]
    with patch("rewriter.TextRewriter._call_llm", return_value=sample) as mock_llm:
        pipeline = StandardHumanizePipeline()
        pipeline.process(sample, mode=mode, level=RewriteLevel.MODERATE)
    assert mock_llm.called
    user_payload = mock_llm.call_args_list[0].args[1]
    assert f'"mode": "{mode.value}"' in user_payload
    expected_temp = get_recommended_temperature(mode, RewriteLevel.MODERATE)
    assert mock_llm.call_args_list[0].kwargs["temperature"] == expected_temp
