"""Document processor: async job store, cancellation tokens, memory monitoring, and privacy-safe logging."""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from typing import Any, Dict, Optional

from cache_limiter import get_redis_client

logger = logging.getLogger(__name__)

_JOB_LOCK = threading.Lock()
_IN_MEMORY_JOBS: Dict[str, Dict[str, Any]] = {}
_CANCELLED_IDS: Dict[str, float] = {}


class JobCancelledError(Exception):
    """Raised when a document processing job is cancelled by the client."""


def get_memory_snapshot() -> Dict[str, Any]:
    """Return process memory usage in MB for operational diagnostics."""
    try:
        import os
        import psutil
        proc = psutil.Process(os.getpid())
        mem = proc.memory_info()
        return {
            "rss_mb": round(mem.rss / (1024 * 1024), 1),
            "vms_mb": round(mem.vms / (1024 * 1024), 1),
        }
    except Exception:
        return {"rss_mb": 0.0, "vms_mb": 0.0}


def create_job(document_id: Optional[str] = None, user_id: str = "anonymous") -> str:
    """Create a trackable document job record (never stores private document text in logs)."""
    job_id = document_id or str(uuid.uuid4())
    record = {
        "document_id": job_id,
        "user_id": user_id,
        "status": "queued",
        "stage": 0,
        "stage_label": "Queued",
        "progress": 0,
        "cancelled": False,
        "result": None,
        "error": None,
        "updated_at": time.time(),
    }
    _save_job(job_id, record)
    return job_id


def update_job(job_id: str, **updates: Any) -> None:
    record = get_job(job_id)
    if not record:
        return
    record.update(updates)
    record["updated_at"] = time.time()
    _save_job(job_id, record)


def cancel_job(job_id: str) -> bool:
    """Mark a job or request ID as cancelled."""
    with _JOB_LOCK:
        _CANCELLED_IDS[job_id] = time.time() + 3600
    record = get_job(job_id)
    if record:
        record["cancelled"] = True
        record["status"] = "cancelled"
        record["stage_label"] = "Cancelled"
        record["updated_at"] = time.time()
        _save_job(job_id, record)
        return True
    return True


def is_cancelled(job_id: Optional[str]) -> bool:
    if not job_id:
        return False
    now = time.time()
    with _JOB_LOCK:
        exp = _CANCELLED_IDS.get(job_id)
        if exp and exp > now:
            return True
    record = get_job(job_id)
    return bool(record and record.get("cancelled"))


def check_not_cancelled(job_id: Optional[str]) -> None:
    if is_cancelled(job_id):
        raise JobCancelledError("Document processing was cancelled.")


def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    r = get_redis_client()
    key = f"docjob:{job_id}"
    if r is not None:
        try:
            raw = r.get(key)
            if raw:
                return json.loads(raw.decode("utf-8"))
        except Exception:
            pass
    with _JOB_LOCK:
        item = _IN_MEMORY_JOBS.get(job_id)
        return dict(item) if item else None


def _save_job(job_id: str, record: Dict[str, Any]) -> None:
    r = get_redis_client()
    key = f"docjob:{job_id}"
    if r is not None:
        try:
            r.setex(key, 3600, json.dumps(record))
            return
        except Exception:
            pass
    with _JOB_LOCK:
        # Evict old jobs to prevent unbounded memory growth
        if len(_IN_MEMORY_JOBS) > 500:
            oldest = sorted(_IN_MEMORY_JOBS.items(), key=lambda kv: kv[1].get("updated_at", 0))[:100]
            for old_key, _ in oldest:
                _IN_MEMORY_JOBS.pop(old_key, None)
        _IN_MEMORY_JOBS[job_id] = record
