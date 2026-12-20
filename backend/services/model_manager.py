"""Lazy local Hugging Face model manager with LRU eviction, device detection, and concurrency guard."""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from typing import Any, Callable, Dict, Optional, Tuple

from config import (
    ENABLE_HUMARIN,
    ENABLE_LOCAL_MODELS,
    ENABLE_PEGASUS,
    ENABLE_VAMSI,
    MAX_CONCURRENT_INFERENCE,
    MAX_LOADED_MODELS,
    MODEL_CPU_THREADS,
    MODEL_DEVICE,
)
from services.document_processor import get_memory_snapshot

logger = logging.getLogger(__name__)

MODEL_IDS = {
    "pegasus": "tuner007/pegasus_paraphrase",
    "humarin": "humarin/chatgpt_paraphraser_on_T5_base",
    "vamsi": "Vamsi/T5_Paraphrase_Paws",
}

MODEL_MAX_TOKENS = {
    "pegasus": 60,   # Configured max_position_embeddings on tuner007/pegasus_paraphrase
    "humarin": 128,  # Trained max_length on humarin/chatgpt_paraphraser_on_T5_base
    "vamsi": 256,    # Practical sentence cap for Vamsi/T5_Paraphrase_Paws
}


def has_torch_transformers() -> bool:
    try:
        import torch  # noqa: F401
        import transformers  # noqa: F401
        return True
    except ImportError:
        return False


def resolve_device(requested: Optional[str] = None) -> str:
    choice = (requested or MODEL_DEVICE or "auto").strip().lower()
    if choice == "cpu":
        return "cpu"
    try:
        import torch
        if choice == "cuda":
            return "cuda" if torch.cuda.is_available() else "cpu"
        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "cpu"


class ModelManager:
    """Thread-safe lazy loader enforcing MAX_LOADED_MODELS and MAX_CONCURRENT_INFERENCE."""

    def __init__(
        self,
        max_loaded_models: Optional[int] = None,
        max_concurrent_inference: Optional[int] = None,
        device: Optional[str] = None,
        cpu_threads: Optional[int] = None,
    ):
        self.max_loaded_models = max(1, max_loaded_models if max_loaded_models is not None else MAX_LOADED_MODELS)
        self.max_concurrent_inference = max(
            1, max_concurrent_inference if max_concurrent_inference is not None else MAX_CONCURRENT_INFERENCE
        )
        self.device = resolve_device(device)
        self.cpu_threads = max(1, cpu_threads if cpu_threads is not None else MODEL_CPU_THREADS)
        self._lock = threading.Lock()
        self._semaphore = threading.Semaphore(self.max_concurrent_inference)
        self._loaded: OrderedDict[str, Tuple[Any, Any]] = OrderedDict()
        self._load_times_ms: Dict[str, float] = {}

    def is_model_enabled(self, key: str) -> bool:
        if not ENABLE_LOCAL_MODELS:
            return False
        flags = {"pegasus": ENABLE_PEGASUS, "humarin": ENABLE_HUMARIN, "vamsi": ENABLE_VAMSI}
        return bool(flags.get(key, False))

    def get_or_load(
        self,
        key: str,
        loader: Optional[Callable[[str, str], Tuple[Any, Any]]] = None,
    ) -> Optional[Tuple[Any, Any]]:
        """Load (tokenizer, model) lazily with LRU eviction; never downloads weights during API calls."""
        if key not in MODEL_IDS:
            return None

        with self._lock:
            if key in self._loaded:
                self._loaded.move_to_end(key)
                return self._loaded[key]

        t0 = time.monotonic()
        try:
            if loader is not None:
                tok, model = loader(MODEL_IDS[key], self.device)
            else:
                tok, model = self._default_hf_load(MODEL_IDS[key])
        except Exception as err:
            logger.info("Local model '%s' unavailable (%s).", key, type(err).__name__)
            return None

        with self._lock:
            # Evict least-recently-used models to honor MAX_LOADED_MODELS
            while len(self._loaded) >= self.max_loaded_models:
                evicted_key, _ = self._loaded.popitem(last=False)
                logger.info("Evicted local model '%s' to stay within MAX_LOADED_MODELS=%d.", evicted_key, self.max_loaded_models)
                self._release_cuda_cache()

            self._loaded[key] = (tok, model)
            self._load_times_ms[key] = round((time.monotonic() - t0) * 1000, 1)
            return self._loaded[key]

    def _default_hf_load(self, model_id: str) -> Tuple[Any, Any]:
        import torch
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        torch.set_num_threads(self.cpu_threads)
        # Never download multi-GB weights inside a normal request path; require local cache.
        tokenizer = AutoTokenizer.from_pretrained(model_id, local_files_only=True)
        model = AutoModelForSeq2SeqLM.from_pretrained(model_id, local_files_only=True)
        model.to(self.device)
        model.eval()
        return tokenizer, model

    def _release_cuda_cache(self) -> None:
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    @contextmanager
    def inference_slot(self, timeout_seconds: float = 30.0):
        acquired = self._semaphore.acquire(timeout=timeout_seconds)
        if not acquired:
            raise TimeoutError("Local inference concurrency limit reached.")
        try:
            yield
        finally:
            self._semaphore.release()

    def unload_all(self) -> None:
        with self._lock:
            self._loaded.clear()
        self._release_cuda_cache()

    def status(self) -> Dict[str, Any]:
        with self._lock:
            loaded = list(self._loaded.keys())
            load_times = dict(self._load_times_ms)
        return {
            "enabled": ENABLE_LOCAL_MODELS,
            "device": self.device,
            "torch_transformers_available": has_torch_transformers(),
            "max_loaded_models": self.max_loaded_models,
            "max_concurrent_inference": self.max_concurrent_inference,
            "loaded_models": loaded,
            "load_times_ms": load_times,
            "enabled_models": {k: self.is_model_enabled(k) for k in MODEL_IDS},
            "memory": get_memory_snapshot(),
        }


_global_manager: Optional[ModelManager] = None
_manager_lock = threading.Lock()


def get_model_manager() -> ModelManager:
    global _global_manager
    with _manager_lock:
        if _global_manager is None:
            _global_manager = ModelManager()
        return _global_manager
