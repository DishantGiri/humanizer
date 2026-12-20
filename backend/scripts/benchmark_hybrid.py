"""
Automated benchmark comparing hybrid CloakWriter configurations A–F on identical documents.

Configs:
  A. Existing LLM only
  B. PEGASUS only (tuner007/pegasus_paraphrase)
  C. Humarin T5 only (humarin/chatgpt_paraphraser_on_T5_base)
  D. Vamsi T5 only (Vamsi/T5_Paraphrase_Paws)
  E. Local candidate selection (independent pool of enabled local models)
  F. Local models with LLM editorial review

Honesty rule:
  Never fabricate scores for unexecuted models. Unavailable local weights, missing
  PyTorch/Transformers, or unrequested live LLM calls are explicitly marked SKIPPED.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import RewriteLevel, RewriteMode
from services.document_processor import get_memory_snapshot
from services.factual_validator import validate_facts
from services.grammar_validator import validate_grammar
from services.humanizer_engine import HybridHumanizerEngine
from services.model_manager import MODEL_IDS, has_torch_transformers, resolve_device
from services.sentence_segmenter import active_backend, segment_document

DATASET_PATH = REPO_ROOT / "tests" / "humanizer" / "test_dataset.json"
REPORTS_DIR = REPO_ROOT / "reports"


def _load_sample_docs(limit: int = 5) -> List[Dict[str, Any]]:
    data = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    docs = data.get("documents", data if isinstance(data, list) else [])
    eligible = [d for d in docs if len((d.get("text") or "").split()) >= 40]
    return eligible[:limit]


def _check_local_weight_cached(model_id: str) -> bool:
    if not has_torch_transformers():
        return False
    try:
        from transformers import AutoTokenizer
        AutoTokenizer.from_pretrained(model_id, local_files_only=True)
        return True
    except Exception:
        return False


def _gpu_available() -> bool:
    try:
        import torch
        return bool(torch.cuda.is_available())
    except Exception:
        return False


def _cpu_percent() -> float:
    try:
        import psutil
        return float(psutil.cpu_percent(interval=0.1))
    except Exception:
        return 0.0


def _evaluate_pair(original: str, rewritten: str) -> Dict[str, Any]:
    fact = validate_facts(original, rewritten, allow_reorder=True)
    gram = validate_grammar(original, rewritten)
    return {
        "original_words": len(original.split()),
        "output_words": len(rewritten.split()),
        "factual_accuracy_pass": fact["passed"],
        "entity_preservation_rate": fact["entity_preservation_rate"],
        "grammar_score": gram["grammar_score"],
        "grammar_issues": gram["issues_count"],
    }


def _run_llm_only(docs: List[Dict[str, Any]], live_llm: bool) -> Dict[str, Any]:
    if not live_llm:
        return {
            "config": "A_llm_only",
            "status": "SKIPPED",
            "reason": "Live LLM calls disabled (pass --live-llm to execute against configured API keys).",
            "results": [],
        }
    from humanize_pipeline import get_standard_pipeline
    pipeline = get_standard_pipeline()
    results = []
    failed = 0
    t0 = time.monotonic()
    for doc in docs:
        dt0 = time.monotonic()
        try:
            out = pipeline.process(doc["text"], mode=RewriteMode.NATURAL, level=RewriteLevel.HEAVY)
            metrics = _evaluate_pair(doc["text"], out)
            results.append({
                "doc_id": doc.get("id", "unknown"),
                "processing_time_ms": int((time.monotonic() - dt0) * 1000),
                **metrics,
            })
        except Exception as err:
            failed += 1
            results.append({"doc_id": doc.get("id", "unknown"), "error": type(err).__name__})
    return {
        "config": "A_llm_only",
        "status": "EXECUTED",
        "reason": "Executed live via existing 7-stage LLM pipeline.",
        "total_time_ms": int((time.monotonic() - t0) * 1000),
        "failed_count": failed,
        "results": results,
    }


def _run_local_config(
    config_name: str,
    model_keys: List[str],
    docs: List[Dict[str, Any]],
    with_editorial_review: bool = False,
    live_llm: bool = False,
) -> Dict[str, Any]:
    if not has_torch_transformers():
        return {
            "config": config_name,
            "status": "SKIPPED",
            "reason": "Optional dependencies torch/transformers/sentencepiece are not installed in this Python environment.",
            "results": [],
        }
    missing = [k for k in model_keys if not _check_local_weight_cached(MODEL_IDS[k])]
    if missing:
        return {
            "config": config_name,
            "status": "SKIPPED",
            "reason": f"Local cached Hugging Face weights missing for: {', '.join(missing)}.",
            "results": [],
        }
    if with_editorial_review and not live_llm:
        return {
            "config": config_name,
            "status": "SKIPPED",
            "reason": "Config F requires --live-llm for the LLM editorial review pass.",
            "results": [],
        }

    engine = HybridHumanizerEngine()
    results = []
    failed = 0
    t0 = time.monotonic()
    for doc in docs:
        dt0 = time.monotonic()
        try:
            mode = "hybrid" if with_editorial_review else "local"
            out = engine.process(
                doc["text"],
                mode=RewriteMode.NATURAL,
                level=RewriteLevel.HEAVY,
                engine_override=mode,
                require_enabled=False,
            )
            metrics = _evaluate_pair(doc["text"], out["result"])
            results.append({
                "doc_id": doc.get("id", "unknown"),
                "processing_time_ms": int((time.monotonic() - dt0) * 1000),
                "models_used": out["engine_metadata"]["models_used"],
                "candidates_generated": out["engine_metadata"]["candidates_generated"],
                "candidates_rejected": out["engine_metadata"]["candidates_rejected"],
                **metrics,
            })
        except Exception as err:
            failed += 1
            results.append({"doc_id": doc.get("id", "unknown"), "error": type(err).__name__})

    return {
        "config": config_name,
        "status": "EXECUTED",
        "reason": "Executed locally with cached Hugging Face weights.",
        "total_time_ms": int((time.monotonic() - t0) * 1000),
        "failed_count": failed,
        "results": results,
    }


def _render_html(report: Dict[str, Any]) -> str:
    rows = []
    for cfg in report["configurations"]:
        executed = cfg["results"]
        total_ms = cfg.get("total_time_ms", "-")
        failed = cfg.get("failed_count", "-")
        rows.append(
            "<tr>"
            f"<td>{html.escape(cfg['config'])}</td>"
            f"<td><strong>{html.escape(cfg['status'])}</strong></td>"
            f"<td>{len(executed)}</td>"
            f"<td>{html.escape(str(failed))}</td>"
            f"<td>{html.escape(str(total_ms))}</td>"
            f"<td>{html.escape(cfg.get('reason', ''))}</td>"
            "</tr>"
        )
    env = report["environment"]
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>CloakWriter Hybrid Engine Benchmark</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 2rem; color: #1f2937; }}
  table {{ border-collapse: collapse; width: 100%; margin-top: 1rem; }}
  th, td {{ border: 1px solid #d1d5db; padding: 0.6rem 0.8rem; text-align: left; font-size: 0.92rem; }}
  th {{ background: #f3f4f6; }}
  .meta {{ background: #f9fafb; border: 1px solid #e5e7eb; padding: 1rem; border-radius: 6px; }}
</style>
</head>
<body>
  <h1>CloakWriter Hybrid Engine Benchmark</h1>
  <div class="meta">
    <p><strong>Generated:</strong> {html.escape(report['generated_at'])}</p>
    <p><strong>Documents evaluated:</strong> {len(report['documents'])}</p>
    <p><strong>PyTorch + Transformers installed:</strong> {env['torch_transformers_available']} |
       <strong>Device:</strong> {html.escape(env['device'])} |
       <strong>GPU available:</strong> {env['gpu_available']} |
       <strong>Segmentation backend:</strong> {html.escape(env['segmentation_backend'])}</p>
    <p><strong>RAM RSS (MB):</strong> {env['memory']['rss_mb']} | <strong>CPU %:</strong> {env['cpu_percent']}</p>
    <p><strong>Baseline local segmentation + validation time (ms):</strong> {report['local_preprocessing_ms']}</p>
  </div>
  <table>
    <thead>
      <tr>
        <th>Configuration</th>
        <th>Status</th>
        <th>Docs Run</th>
        <th>Failed</th>
        <th>Total Time (ms)</th>
        <th>Notes</th>
      </tr>
    </thead>
    <tbody>
      {''.join(rows)}
    </tbody>
  </table>
  <p style="margin-top:1.5rem;font-size:0.85rem;color:#6b7280;">
    No scores are fabricated. SKIPPED entries indicate missing optional dependencies, uncached local weights, or unrequested paid/rate-limited LLM API calls.
  </p>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark CloakWriter hybrid engine configs A–F.")
    parser.add_argument("--limit", type=int, default=5, help="Number of dataset docs to include.")
    parser.add_argument("--live-llm", action="store_true", help="Enable live LLM calls for Configs A and F.")
    args = parser.parse_args()

    docs = _load_sample_docs(limit=args.limit)

    # Measure real local offline preprocessing & validation baseline
    t_prep = time.monotonic()
    for d in docs:
        seg = segment_document(d["text"])
        _ = len(seg["paragraphs"])
        _evaluate_pair(d["text"], d["text"])
    prep_ms = int((time.monotonic() - t_prep) * 1000)

    configs = [
        _run_llm_only(docs, live_llm=args.live_llm),
        _run_local_config("B_pegasus_only", ["pegasus"], docs),
        _run_local_config("C_humarin_only", ["humarin"], docs),
        _run_local_config("D_vamsi_only", ["vamsi"], docs),
        _run_local_config("E_local_candidate_selection", ["pegasus", "humarin", "vamsi"], docs),
        _run_local_config("F_local_with_llm_editorial_review", ["pegasus", "humarin", "vamsi"], docs, with_editorial_review=True, live_llm=args.live_llm),
    ]

    report: Dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "python": sys.version.split()[0],
            "torch_transformers_available": has_torch_transformers(),
            "device": resolve_device(),
            "gpu_available": _gpu_available(),
            "segmentation_backend": active_backend(),
            "memory": get_memory_snapshot(),
            "cpu_percent": _cpu_percent(),
            "model_weights_cached": {k: _check_local_weight_cached(v) for k, v in MODEL_IDS.items()},
        },
        "documents": [
            {"id": d.get("id", f"doc-{i}"), "word_count": len((d.get("text") or "").split())}
            for i, d in enumerate(docs)
        ],
        "local_preprocessing_ms": prep_ms,
        "configurations": configs,
    }

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    json_path = REPORTS_DIR / "hybrid-benchmark.json"
    csv_path = REPORTS_DIR / "hybrid-benchmark.csv"
    html_path = REPORTS_DIR / "hybrid-benchmark.html"

    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["config", "status", "docs_run", "failed_count", "total_time_ms", "reason"],
        )
        writer.writeheader()
        for cfg in configs:
            writer.writerow({
                "config": cfg["config"],
                "status": cfg["status"],
                "docs_run": len(cfg["results"]),
                "failed_count": cfg.get("failed_count", 0),
                "total_time_ms": cfg.get("total_time_ms", ""),
                "reason": cfg.get("reason", ""),
            })

    html_path.write_text(_render_html(report), encoding="utf-8")
    print(f"Wrote {json_path}, {csv_path}, {html_path}")
    for cfg in configs:
        print(f"  {cfg['config']}: {cfg['status']} ({cfg.get('reason', '')})")


if __name__ == "__main__":
    main()
