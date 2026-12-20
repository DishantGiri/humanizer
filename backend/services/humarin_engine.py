"""Optional local Humarin T5 paraphraser adapter (humarin/chatgpt_paraphraser_on_T5_base)."""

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


def _format_prompt(sentence: str) -> str:
    return f"paraphrase: {sentence} </s>"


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


class HumarinParaphraseEngine:
    """General English adapter for humarin/chatgpt_paraphraser_on_T5_base (OpenRAIL, max 128 tokens)."""

    model_key = "humarin"
    model_id = MODEL_IDS["humarin"]
    max_tokens = MODEL_MAX_TOKENS["humarin"]  # 128 tokens trained max_length

    def __init__(self, manager: Optional[ModelManager] = None):
        self.manager = manager or get_model_manager()

    def is_enabled(self) -> bool:
        return self.manager.is_model_enabled(self.model_key)

    def generate_candidates(
        self,
        sentences: List[str],
        num_candidates: int = 3,
        batch_size: Optional[int] = None,
        loader: Optional[Callable[[str, str], Tuple[Any, Any]]] = None,
        require_enabled: bool = True,
    ) -> Dict[str, Any]:
        """
        Generate independent paraphrase candidates for sentences within 128 tokens.
        Oversized sentences are NEVER truncated; they are returned in `oversized`.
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

        eligible: List[Tuple[str, str]] = []
        for s in sentences:
            prompt = _format_prompt(s)
            try:
                tok_len = _count_tokens(tokenizer, prompt)
            except Exception as err:
                result["errors"].append(f"Tokenization failed ({type(err).__name__}).")
                result["oversized"].append(s)
                continue
            if tok_len > self.max_tokens:
                result["oversized"].append(s)
            else:
                eligible.append((s, prompt))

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
                        prompts = [p for _, p in chunk]
                        batch = tokenizer(
                            prompts,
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
                            num_beam_groups=num_beams if num_return > 1 and num_beams % num_return == 0 else 1,
                            diversity_penalty=0.6 if (num_return > 1 and num_beams % num_return == 0) else 0.0,
                            num_return_sequences=num_return,
                            repetition_penalty=1.2,
                            no_repeat_ngram_size=2,
                            early_stopping=True,
                            do_sample=False,
                        )
                        decoded = tokenizer.batch_decode(outputs, skip_special_tokens=True)
                        for idx, (orig, _) in enumerate(chunk):
                            slice_out = decoded[idx * num_return : (idx + 1) * num_return]
                            result["candidates"][orig] = _dedup_keep_order(slice_out)
        except Exception as err:
            logger.warning("Humarin T5 inference failed (%s).", type(err).__name__)
            result["errors"].append(f"Inference failed ({type(err).__name__}).")

        return result
