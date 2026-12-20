"""
Live end-to-end humanization test across all 6 primary modes + short_essay + academic/heavy.

Evaluates actual outputs from the configured LLM providers using CloakWriter's
real pipeline, quality analyzer, consistency checker, and AI forensic checker (0-27).
Optionally scans via ZeroGPT ONLY if ZEROGPT_API_KEY has available credits.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
load_dotenv(BACKEND_DIR / ".env")
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from ai_checker import AICheckEngine
from config import RewriteLevel, RewriteMode
from humanize_pipeline import get_standard_pipeline
from services.humanizer import SevenStageHumanizeEngine
from prompts.cloakwriter_prompts import matches_short_essay
from rewrite_quality import consistency_issue
from services.quality_analyzer import build_quality_analysis
from writing import WritingSettings

SAMPLES = {
    "math": (
        "Calculus is a branch of mathematics that focuses on change and accumulation. "
        "It is divided into two main areas: differentiation and integration. "
        "Differentiation is concerned with the rate at which things change, while "
        "integration deals with the accumulation of quantities over time or space. "
        "These concepts are fundamental in understanding various real-world phenomena.\n\n"
        "Differentiation helps in analyzing how one quantity changes in response to another. "
        "For example, in physics, it is used to determine the speed of a moving object by "
        "examining how its position changes over time. In business, companies rely on it to "
        "study how profits vary with changes in production or pricing strategies. Medicine "
        "also benefits from differentiation, particularly in understanding the spread of "
        "diseases by analyzing infection rates over time.\n\n"
        "Integration, on the other hand, focuses on summing up small parts to determine "
        "the whole. It is widely used in physics to compute distances traveled when speed "
        "varies over time. Engineers apply it when designing structures, ensuring that "
        "materials are distributed in a way that supports weight effectively. In economics, "
        "integration helps estimate total revenue over a period by adding up earnings from "
        "different time intervals. Environmental science uses it to measure the total amount "
        "of pollutants released into the air or water over a given period.\n\n"
        "Calculus is not just an abstract mathematical tool but a way to understand and "
        "predict the world around us. From designing safer roads to optimizing energy "
        "consumption, it provides valuable insights across countless disciplines. Its ability "
        "to explain patterns of change and accumulation makes it indispensable in science, "
        "engineering, economics, and beyond."
    ),
    "biology": (
        "Cellular respiration is a fundamental biological process that allows living organisms "
        "to convert the energy stored in food into a usable form. This process occurs in both "
        "plants and animals, providing the energy required for essential life functions such as "
        "movement, growth, and repair. The process primarily takes place in the mitochondria of "
        "eukaryotic cells, which are often referred to as the powerhouses of the cell due to "
        "their role in energy production.\n\n"
        "The process begins when organic molecules, such as glucose, enter the cell and undergo "
        "a series of controlled biochemical reactions. Initially, glucose is broken down in the "
        "cytoplasm in a sequence of reactions that do not require oxygen. This early stage results "
        "in the production of smaller molecules and a limited amount of energy. These smaller "
        "molecules are then transported into the mitochondria, where they undergo further "
        "breakdown in the presence of oxygen. During this stage, energy-rich molecules are "
        "generated, which store and transport energy within the cell.\n\n"
        "Overall, cellular respiration is a crucial process that sustains life by ensuring a "
        "continuous supply of energy. By carefully regulating the breakdown of food molecules "
        "and capturing energy in a usable form, living organisms maintain their complex structures "
        "and functions, allowing them to grow, respond to their environment, and reproduce effectively."
    ),
    "butwal": (
        "Butwal is a lovely and growing city in Nepal's Lumbini Province's Rupandehi District. "
        "It serves as a doorway between the Terai and the hilly areas and is located close to "
        "the base of the Chure Hills. The city serves as a center for industry, trade, education, "
        "and transportation. People travel to Butwal from all over Nepal in search of employment, "
        "education, and business possibilities. They can find schools, colleges, hospitals, "
        "shopping malls, hotels, and markets. Particularly well-known locations include Golpark, "
        "Amarpath, and Traffic Chowk. Butwal attracts tourists with its natural beauty. The Tinau "
        "River flows through the city, which is surrounded by verdant hills, rivers, and scenery. "
        "Families frequently congregate along the riverbanks and at other locations including "
        "Manimukunda Sen Park, Siddhababa Temple, and Hill Park."
    ),
}

CASES = [
    {"id": "standard_ultra", "sample": "math", "mode": RewriteMode.STANDARD, "level": RewriteLevel.ULTRA, "short_essay": False},
    {"id": "fluency_ultra", "sample": "math", "mode": RewriteMode.FLUENCY, "level": RewriteLevel.ULTRA, "short_essay": False},
    {"id": "natural_ultra", "sample": "math", "mode": RewriteMode.NATURAL, "level": RewriteLevel.ULTRA, "short_essay": False},
    {"id": "professional_ultra", "sample": "math", "mode": RewriteMode.PROFESSIONAL, "level": RewriteLevel.ULTRA, "short_essay": False},
    {"id": "academic_heavy", "sample": "biology", "mode": RewriteMode.ACADEMIC, "level": RewriteLevel.HEAVY, "short_essay": False},
    {"id": "academic_ultra", "sample": "biology", "mode": RewriteMode.ACADEMIC, "level": RewriteLevel.ULTRA, "short_essay": False},
    {"id": "creative_ultra", "sample": "butwal", "mode": RewriteMode.CREATIVE, "level": RewriteLevel.ULTRA, "short_essay": False},
    {"id": "butwal_short_essay", "sample": "butwal", "mode": RewriteMode.NATURAL, "level": RewriteLevel.ULTRA, "short_essay": True},
]

# Pass criteria for internal quality verification (NOT detector guarantee)
def evaluate_pass(row: Dict[str, Any]) -> tuple[bool, List[str]]:
    fails: List[str] = []
    if row["fallback_reason"] != "none":
        fails.append(f"fallback={row['fallback_reason']}")
    if row["paraphrasing_depth"] < 15.0:
        fails.append(f"low_depth={row['paraphrasing_depth']}%")
    if row["consistency_issue"]:
        fails.append(f"consistency_issue={row['consistency_issue']}")
    if row["short_essay"] and not row["short_essay_valid"]:
        fails.append("invalid_short_essay_layout")
    if row["factual_preservation"] < 70.0:
        fails.append(f"low_facts={row['factual_preservation']}%")
    if row["grammar_after"] < 75.0:
        fails.append(f"low_grammar={row['grammar_after']}")
    return len(fails) == 0, fails


def main() -> None:
    engine = SevenStageHumanizeEngine()
    results: List[Dict[str, Any]] = []
    passed_count = 0

    for case in CASES:
        orig = SAMPLES[case["sample"]]
        settings = WritingSettings(short_essay=case["short_essay"])
        settings._language = "en"
        notes: List[str] = []

        t0 = time.monotonic()
        chain = engine.run_chain(
            orig,
            target_lang="en",
            mode=case["mode"],
            level=case["level"],
            apply_detection_feedback=True,
            preserve_markdown=False,
            settings=settings,
            notes=notes,
        )
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        rew = chain["result"]

        qa = build_quality_analysis(orig, rew, mode=case["mode"], level=case["level"], is_markdown=case["short_essay"], english=True)
        ai_before = AICheckEngine.analyze(orig).to_dict()
        ai_after = AICheckEngine.analyze(rew).to_dict()
        format_override = bool(case["short_essay"])
        allow_reorder = int(case["level"]) >= 3 or format_override
        c_issue = consistency_issue(orig, rew, allow_reorder=allow_reorder, format_override=format_override)

        row: Dict[str, Any] = {
            "id": case["id"],
            "mode": case["mode"].value,
            "level": case["level"].name.lower(),
            "short_essay": case["short_essay"],
            "short_essay_valid": matches_short_essay(rew) if case["short_essay"] else None,
            "elapsed_ms": elapsed_ms,
            "fallback_reason": chain.get("fallback_reason", "none"),
            "notes": notes,
            "steps_count": len(chain.get("steps", [])),
            "words_before": qa["before"]["word_count"],
            "words_after": qa["after"]["word_count"],
            "paraphrasing_depth": qa["paraphrasing_depth"],
            "factual_preservation": qa["factual_preservation"],
            "readability_before": qa["before"]["readability_score"],
            "readability_after": qa["after"]["readability_score"],
            "grammar_before": qa["before"].get("grammar_score", 100.0),
            "grammar_after": qa["after"].get("grammar_score", 100.0),
            "ai_score_before": f"{ai_before['overall_score']}/{ai_before['max_score']} ({ai_before['verdict']})",
            "ai_score_after": f"{ai_after['overall_score']}/{ai_after['max_score']} ({ai_after['verdict']})",
            "consistency_issue": c_issue,
            "warnings": qa["warnings"],
            "token_usage": chain.get("token_usage"),
            "original_text": orig,
            "rewritten_text": rew,
        }
        ok, fails = evaluate_pass(row)
        row["passed"] = ok
        row["failures"] = fails
        if ok:
            passed_count += 1
        results.append(row)

        tag = "PASS" if ok else "FAIL"
        print(
            f"[{tag}] {case['id']:20s} | depth={row['paraphrasing_depth']:5.1f}% | "
            f"facts={row['factual_preservation']:5.1f}% | "
            f"read={row['readability_before']:4.1f}->{row['readability_after']:4.1f} | "
            f"ai={row['ai_score_before']} -> {row['ai_score_after']} | "
            f"words={row['words_before']}->{row['words_after']} | "
            f"fb={row['fallback_reason']} | {elapsed_ms}ms"
            + (f" | FAILS: {', '.join(fails)}" if fails else "")
        )
        time.sleep(1.5)

    out_path = REPO_ROOT / "reports" / "live-mode-test-results.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSummary: {passed_count}/{len(results)} passed -> {out_path}")


if __name__ == "__main__":
    main()
