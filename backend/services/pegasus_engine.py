"""Optional local PEGASUS paraphraser adapter (tuner007/pegasus_paraphrase, max 60 tokens)."""

from __future__ import annotations

import logging
from contextlib import nullcontext
from typing import Any, Callable, Dict, List, Optional, Tuple

from config import INFERENCE_BATCH_SIZE
from services.model_manager import MODEL_IDS, MODEL_MAX_TOKENS, ModelManager, get_model_manager

logger = logging.getLogger(__name__)


def _inference_ctx():
    try:
        import torch
        return torch.inference_mode()
    except ImportError:
        return nullcontext()


def _count_tokens(tokenizer: Any, text: str) -> int:
    encoded = tokenizer(text, add_special_tokens=True, truncation=False, return_tensors=None)
    ids = encoded["input_ids"] if isinstance(encoded, dict) else encoded.input_ids
    if ids and isinstance(ids[0], list):
        return len(ids[0])
    return len(ids)


def _dedup_keep_order(items: List[str]) -> List[str]:
    seen: set[str] = set()
    out: List[str] = []
    for item in items:
        clean = item.strip()
        key = clean.lower()
        if clean and key not in seen:
            seen.add(key)
            out.append(clean)
    return out


class PegasusParaphraseEngine:
    """Short-sentence adapter for tuner007/pegasus_paraphrase (Apache 2.0)."""

    model_key = "pegasus"
    model_id = MODEL_IDS["pegasus"]
    max_tokens = MODEL_MAX_TOKENS["pegasus"]  # 60 tokens per config.json max_position_embeddings

    def __init__(self, manager: Optional[ModelManager] = None):
        self.manager = manager or get_model_manager()

    def is_enabled(self) -> bool:
        return self.manager.is_model_enabled(self.model_key)

    def generate_candidates(
        self,
        sentences: List[str],
        num_candidates: int = 2,
        batch_size: Optional[int] = None,
        loader: Optional[Callable[[str, str], Tuple[Any, Any]]] = None,
        require_enabled: bool = True,
    ) -> Dict[str, Any]:
        """
        Generate independent paraphrase candidates for eligible short sentences.
        Oversized sentences (> 60 tokens) are NEVER truncated; they are returned in `oversized`.
        """
        result: Dict[str, Any] = {
            "model_key": self.model_key,
            "model_id": self.model_id,
            "available": False,
            "candidates": {},
            "oversized": [],
            "errors": [],
        }
        if not sentences:
            return result
        if require_enabled and not self.is_enabled():
            return result

        loaded = self.manager.get_or_load(self.model_key, loader=loader)
        if loaded is None:
            result["errors"].append("Model weights unavailable locally.")
            return result

        tokenizer, model = loaded
        result["available"] = True
        if hasattr(model, "eval"):
            model.eval()

        eligible: List[str] = []
        for s in sentences:
            try:
                tok_len = _count_tokens(tokenizer, s)
            except Exception as err:
                result["errors"].append(f"Tokenization failed ({type(err).__name__}).")
                result["oversized"].append(s)
                continue
            if tok_len > self.max_tokens:
                result["oversized"].append(s)
            else:
                eligible.append(s)

        if not eligible:
            return result

        bs = max(1, batch_size or INFERENCE_BATCH_SIZE)
        num_return = max(1, min(num_candidates, 5))
        num_beams = max(num_return, 4)

        try:
            with self.manager.inference_slot():
                with _inference_ctx():
                    for start in range(0, len(eligible), bs):
                        chunk = eligible[start : start + bs]
                        batch = tokenizer(
                            chunk,
                            truncation=False,
                            padding=True,
                            return_tensors="pt",
                        )
                        if hasattr(batch, "to") and hasattr(model, "device"):
                            batch = batch.to(model.device)
                        outputs = model.generate(
                            **batch,
                            max_new_tokens=self.max_tokens,
                            num_beams=num_beams,
                            num_return_sequences=num_return,
                            early_stopping=True,
                            do_sample=False,
                        )
                        decoded = tokenizer.batch_decode(outputs, skip_special_tokens=True)
                        for idx, orig in enumerate(chunk):
                            slice_out = decoded[idx * num_return : (idx + 1) * num_return]
                            result["candidates"][orig] = _dedup_keep_order(slice_out)
        except Exception as err:
            logger.warning("PEGASUS inference failed (%s).", type(err).__name__)
            result["errors"].append(f"Inference failed ({type(err).__name__}).")

        return result
