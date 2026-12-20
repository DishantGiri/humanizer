"""
Text Rewriter module supporting:
1. Groq LLM inference with automatic 5-request API key pool rotation.
2. OpenRouter API integration (DeepSeek / Qwen / custom models).
3. Gemini LLM fallback redundancy with key pool rotation.
4. Multi-turn conversational rewriting for cross-lingual linguistic distance pipelines.
"""

import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
import logging
from typing import Optional, List, Dict, Any
import httpx
from groq import Groq, APIError, APITimeoutError, RateLimitError, AuthenticationError

from config import (
    GROQ_API_KEY,
    GROQ_API_KEYS,
    GROQ_MODEL,
    GROQ_FALLBACK_MODEL,
    GEMINI_MODEL,
    GEMINI_API_KEYS,
    OPENROUTER_API_KEY,
    OPENROUTER_MODEL,
    OPENROUTER_BASE_URL,
    MAX_RETRIES,
    API_TIMEOUT,
    RewriteMode,
    RewriteLevel,
)
from prompts import build_rewrite_prompt, build_grammar_prompt, build_sentence_alternatives_prompt
from prompts.cloakwriter_prompts import get_recommended_temperature
from prompts.cloakwriter_v5 import build_editorial_review_messages
from humanizer import extract_final_output
from writing import WritingSettings

logger = logging.getLogger(__name__)


class RewriteError(Exception):
    """Raised when rewriting fails after all retries."""
    pass


# The rewriter is shared, but the generation budget belongs to one document.
_calls_left = ContextVar("rewrite_calls_left", default=None)
_token_usage = ContextVar("rewrite_token_usage", default=None)


@contextmanager
def generation_budget():
    token = _calls_left.set(1 + MAX_RETRIES)
    usage_token = _token_usage.set({"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "llm_calls": 0})
    try:
        yield
    finally:
        _calls_left.reset(token)
        _token_usage.reset(usage_token)


def get_token_usage() -> dict[str, int]:
    """Return accumulated token usage for the active generation_budget context."""
    current = _token_usage.get()
    return dict(current) if current else {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "llm_calls": 0}


def _record_usage(prompt_tokens: int = 0, completion_tokens: int = 0) -> None:
    current = _token_usage.get()
    if current is None:
        return
    current["prompt_tokens"] += max(0, int(prompt_tokens))
    current["completion_tokens"] += max(0, int(completion_tokens))
    current["total_tokens"] = current["prompt_tokens"] + current["completion_tokens"]
    current["llm_calls"] += 1


def _charge_call():
    remaining = _calls_left.get()
    if remaining is None:
        return
    if remaining <= 0:
        raise RewriteError("Document generation budget exhausted.")
    _calls_left.set(remaining - 1)


# ── Global Request Counter & Lock for 5-Request Key Rotation ───────────────

_gemini_request_counter = 0
_groq_request_counter = 0
_counter_lock = threading.Lock()

# ── Reasoning / Thinking Models ──────────────────────────────────────────────
# These models output internal chain-of-thought by default. We suppress it via
# reasoning_format='hidden' so only the final answer reaches users.
_REASONING_MODELS: set[str] = {
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.6-27b",
}

# Models/endpoints that reject frequency_penalty or presence_penalty
_NO_PENALTY_MODELS: set[str] = set()


def get_next_gemini_key() -> tuple[int, str]:
    """
    Increments global request counter and rotates Gemini API key every 5 requests.
    Returns (key_index_1_based, api_key_string).
    """
    global _gemini_request_counter
    if not GEMINI_API_KEYS:
        raise ValueError("No Gemini API keys configured.")

    with _counter_lock:
        _gemini_request_counter += 1
        current_count = _gemini_request_counter

    # Key index switches every 5 requests: (0..4 -> Key 0, 5..9 -> Key 1, etc.)
    key_idx = ((current_count - 1) // 5) % len(GEMINI_API_KEYS)
    selected_key = GEMINI_API_KEYS[key_idx]

    logger.info(
        "Request #%d │ Gemini Key Pool Rotation: Using Key #%d of %d (5-request rotation cycle)",
        current_count,
        key_idx + 1,
        len(GEMINI_API_KEYS)
    )
    return key_idx + 1, selected_key


def get_next_groq_key() -> tuple[int, str]:
    """
    Increments global request counter and rotates Groq API key every 5 requests.
    Returns (key_index_1_based, api_key_string).
    """
    global _groq_request_counter
    if not GROQ_API_KEYS:
        raise ValueError("No Groq API keys configured.")

    with _counter_lock:
        _groq_request_counter += 1
        current_count = _groq_request_counter

    key_idx = ((current_count - 1) // 5) % len(GROQ_API_KEYS)
    selected_key = GROQ_API_KEYS[key_idx]

    logger.info(
        "Request #%d │ Groq Key Pool Rotation: Using Key #%d of %d (5-request rotation cycle)",
        current_count,
        key_idx + 1,
        len(GROQ_API_KEYS)
    )
    return key_idx + 1, selected_key


class TextRewriter:
    """Sends text to Groq, OpenRouter, or Gemini API with key rotation and fallback redundancy."""

    def __init__(self):
        if GROQ_API_KEY:
            self.groq_client = Groq(api_key=GROQ_API_KEY)
        else:
            self.groq_client = None

        self._retry_at: dict[str, float] = {}
        self.groq_model = GROQ_MODEL
        self.groq_fallback = GROQ_FALLBACK_MODEL
        self.openrouter_api_key = OPENROUTER_API_KEY
        self.openrouter_model = OPENROUTER_MODEL
        self.openrouter_base_url = OPENROUTER_BASE_URL.rstrip("/")

    def _cool_down(self, model: str, response: httpx.Response):
        try:
            seconds = float(response.headers.get("retry-after", "60"))
        except ValueError:
            seconds = 60
        with _counter_lock:
            self._retry_at[model] = time.monotonic() + max(1, seconds)

    def _available(self, model: str) -> bool:
        with _counter_lock:
            return self._retry_at.get(model, 0) <= time.monotonic()

    def _call_openrouter(
        self,
        messages: list[dict],
        model: Optional[str] = None,
        temperature: float = 1.15,
        frequency_penalty: Optional[float] = None,
        presence_penalty: Optional[float] = None,
    ) -> str:
        """
        Call OpenRouter OpenAI-compatible chat completions API.
        """
        if not self.openrouter_api_key:
            raise RewriteError("OpenRouter API key not configured.")

        url = f"{self.openrouter_base_url}/chat/completions"
        target_model = model or self.openrouter_model
        headers = {
            "Authorization": f"Bearer {self.openrouter_api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://cloakwriter.app",
            "X-Title": "CloakWriter Humanizer",
        }
        payload: Dict[str, Any] = {
            "model": target_model,
            "messages": messages,
            "temperature": temperature,
        }
        if target_model not in _NO_PENALTY_MODELS:
            if frequency_penalty is not None:
                payload["frequency_penalty"] = frequency_penalty
            if presence_penalty is not None:
                payload["presence_penalty"] = presence_penalty

        try:
            _charge_call()
            resp = httpx.post(url, headers=headers, json=payload, timeout=API_TIMEOUT)
            if resp.status_code == 400 and ("frequency_penalty" in payload or "presence_penalty" in payload):
                _NO_PENALTY_MODELS.add(target_model)
                payload.pop("frequency_penalty", None)
                payload.pop("presence_penalty", None)
                _charge_call()
                resp = httpx.post(url, headers=headers, json=payload, timeout=API_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
            if data["choices"][0].get("finish_reason") == "length":
                raise RewriteError("Model output was truncated.")
            content = data["choices"][0]["message"]["content"]
            usage = data.get("usage") or {}
            _record_usage(usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))
            if content and content.strip():
                clean_c = extract_final_output(content)
                if clean_c:
                    return clean_c
            raise RewriteError("OpenRouter returned empty response.")
        except Exception as ex:
            raise RewriteError(f"OpenRouter API Error ({target_model}): {ex}")

    def _call_gemini_messages(self, messages: list[dict], temperature: float = 1.0) -> str:
        prompt = "\n\n".join(f"[{m.get('role', 'user').upper()}]\n{m.get('content', '')}" for m in messages)
        return self._call_gemini("", prompt, temperature=temperature)

    def _call_gemini(self, system_prompt: str, user_prompt: str, key_override: Optional[str] = None,
                     temperature: float = 0.5) -> str:
        if not key_override and not GEMINI_API_KEYS:
            raise RewriteError("Gemini API keys not configured.")
        key = key_override or get_next_gemini_key()[1]
        payload = {
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": min(max(temperature, 0.2), 1.0), "topP": 0.95},
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        model = GEMINI_MODEL.removeprefix("models/")
        _charge_call()
        try:
            response = httpx.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": key}, json=payload, timeout=API_TIMEOUT,
            )
            if response.status_code == 429:
                self._cool_down("gemini", response)
            response.raise_for_status()
            body = response.json()
            candidate = body["candidates"][0]
            if candidate.get("finishReason") != "STOP":
                raise RewriteError("Gemini did not finish the rewrite.")
            parts = candidate["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            usage_meta = body.get("usageMetadata") or {}
            _record_usage(usage_meta.get("promptTokenCount", 0), usage_meta.get("candidatesTokenCount", 0))
            clean = extract_final_output(text)
            if not clean:
                raise RewriteError("Gemini returned no edited text.")
            return clean
        except httpx.HTTPStatusError as error:
            raise RewriteError(f"Gemini returned HTTP {error.response.status_code}.") from error
        except (httpx.HTTPError, KeyError, TypeError, ValueError, IndexError) as error:
            raise RewriteError("Gemini request failed or returned an invalid response.") from error

    def _call_groq_messages(
        self,
        messages: list[dict],
        model: Optional[str] = None,
        key_idx_override: Optional[int] = None,
        temperature: float = 1.15,
        frequency_penalty: Optional[float] = None,
        presence_penalty: Optional[float] = None,
        top_p: float = 1.0,
    ) -> str:
        """
        Make a multi-turn chat completion call to Groq API using key rotation.
        """
        if not GROQ_API_KEYS:
            raise RewriteError("Groq API keys not configured.")

        if key_idx_override is not None:
            key_num = (key_idx_override % len(GROQ_API_KEYS)) + 1
            api_key = GROQ_API_KEYS[key_idx_override % len(GROQ_API_KEYS)]
            logger.info("Groq Key Pool Rotation: Using Key #%d of %d", key_num, len(GROQ_API_KEYS))
        else:
            key_num, api_key = get_next_groq_key()

        groq_client = Groq(api_key=api_key, max_retries=0)
        target_model = model or self.groq_model

        # Estimate input prompt tokens (approx 1 token per 3.5 chars) to prevent HTTP 413 TPM limit exceeded (8,000 TPM limit on Groq free/on-demand tier)
        total_prompt_chars = sum(len(m.get("content", "")) for m in messages)
        est_input_tokens = int(total_prompt_chars / 3.5)
        # Leave a safe buffer: total requested (input + completion) <= 7200
        safe_completion_budget = max(400, 7200 - est_input_tokens)
        est_user_tokens = int(len(messages[-1].get("content", "")) / 3.5) if messages else 0
        if est_user_tokens > safe_completion_budget:
            logger.warning(
                "Groq completion budget tight (est_input=%d, est_user=%d, budget=%d, model=%s); consider chunking.",
                est_input_tokens, est_user_tokens, safe_completion_budget, target_model,
            )

        if target_model in _REASONING_MODELS:
            max_tok = min(safe_completion_budget, 4500)
        else:
            max_tok = min(safe_completion_budget, 3000)

        temp = min(max(temperature, 0.2), 1.5)

        # For reasoning/thinking models, instruct Groq to hide chain-of-thought so
        # only the final answer reaches the user (reasoning_format='hidden').
        extra_body: dict = {}
        if target_model in _REASONING_MODELS:
            extra_body["reasoning_format"] = "hidden"
            logger.debug("Groq reasoning model '%s': setting reasoning_format=hidden, max_tok=%d (est_input=%d)", target_model, max_tok, est_input_tokens)

        create_kwargs: Dict[str, Any] = {
            "model": target_model,
            "messages": messages,
            "temperature": temp,
            "max_tokens": max_tok,
            "top_p": top_p,
            "timeout": API_TIMEOUT,
            "extra_body": extra_body if extra_body else None,
        }
        if target_model not in _NO_PENALTY_MODELS:
            if frequency_penalty is not None:
                create_kwargs["frequency_penalty"] = frequency_penalty
            if presence_penalty is not None:
                create_kwargs["presence_penalty"] = presence_penalty

        try:
            try:
                _charge_call()
                response = groq_client.chat.completions.create(**create_kwargs)
            except Exception as param_err:
                err_lower = str(param_err).lower()
                if (
                    ("frequency_penalty" in create_kwargs or "presence_penalty" in create_kwargs)
                    and ("frequency_penalty" in err_lower or "presence_penalty" in err_lower or "unsupported" in err_lower)
                ):
                    _NO_PENALTY_MODELS.add(target_model)
                    create_kwargs.pop("frequency_penalty", None)
                    create_kwargs.pop("presence_penalty", None)
                    _charge_call()
                    response = groq_client.chat.completions.create(**create_kwargs)
                else:
                    raise

            if response.choices[0].finish_reason == "length":
                raise RewriteError("Model output was truncated.")
            content = response.choices[0].message.content
            if not content:
                raise RewriteError(f"Groq API (Key #{key_num}, model {target_model}) returned an empty response.")
            usage = getattr(response, "usage", None)
            if usage is not None:
                _record_usage(getattr(usage, "prompt_tokens", 0) or 0, getattr(usage, "completion_tokens", 0) or 0)
            else:
                _record_usage(est_input_tokens, max(1, len(content) // 4))

            # Strip <think>...</think> tags (safety net for 'raw' format responses).
            content_clean = extract_final_output(content)
            if not content_clean:
                raise RewriteError("Model returned no edited text.")
            return content_clean

        except AuthenticationError:
            raise RewriteError(f"Invalid Groq API key #{key_num}.")
        except RateLimitError as error:
            self._cool_down(target_model, error.response)
            raise RewriteError(f"Groq API Key #{key_num} rate limit reached for {target_model}.")
        except APITimeoutError:
            raise RewriteError(f"Groq API Key #{key_num} request timed out.")
        except Exception as ex:
            raise RewriteError(f"Groq API Error (Key #{key_num}, model {target_model}): {ex}")

    def _call_groq(
        self,
        system_prompt: str,
        user_prompt: str,
        model: Optional[str] = None,
        key_idx_override: Optional[int] = None,
        temperature: float = 1.15,
        frequency_penalty: Optional[float] = 0.45,
        presence_penalty: Optional[float] = 0.30,
    ) -> str:
        """
        Make a call to Groq API using key pool rotation across configured Groq keys.
        """
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        return self._call_groq_messages(
            messages,
            model=model,
            key_idx_override=key_idx_override,
            temperature=temperature,
            frequency_penalty=frequency_penalty,
            presence_penalty=presence_penalty,
        )

    def _call_llm(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 1.15,
        frequency_penalty: Optional[float] = 0.45,
        presence_penalty: Optional[float] = 0.30,
        prefer_fallback_model: bool = False,
    ) -> str:
        """
        Main LLM dispatcher for single-turn system/user queries:
        1. Tries Groq API (primary/fallback model order configurable for cross-model diversity) across all Groq keys.
        2. Tries OpenRouter if configured.
        3. Fallback to Gemini API key pool rotation if all Groq/OpenRouter attempts fail.
        """
        global _groq_request_counter
        # Give each model one opportunity. Retrying every key on the same busy
        # model used to exhaust the document budget before Gemini could run.
        models = [self.groq_model, self.groq_fallback]
        if prefer_fallback_model:
            models.reverse()
        if GROQ_API_KEYS:
            for model in dict.fromkeys(models):
                if not model or not self._available(model):
                    continue
                # Rotate smoothly across Groq keys (1 attempt per model per call,
                # preserving the model-level retry-after cooldown and Gemini budget).
                with _counter_lock:
                    chosen_slot = _groq_request_counter % len(GROQ_API_KEYS)
                    _groq_request_counter = (_groq_request_counter + 1) % max(1, len(GROQ_API_KEYS) * 1000)
                try:
                    return self._call_groq_messages(
                        [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                        model=model,
                        key_idx_override=chosen_slot,
                        temperature=temperature,
                        frequency_penalty=frequency_penalty,
                        presence_penalty=presence_penalty,
                    )
                except RewriteError as error:
                    logger.warning("Groq (%s, Key #%d) unavailable (%s).", model, chosen_slot + 1, type(error).__name__)
        if self.openrouter_api_key:
            try:
                return self._call_openrouter(
                    [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                    temperature=temperature, frequency_penalty=frequency_penalty, presence_penalty=presence_penalty,
                )
            except RewriteError:
                logger.warning("OpenRouter unavailable.")
        if GEMINI_API_KEYS and self._available("gemini"):
            return self._call_gemini(system_prompt, user_prompt, temperature=temperature)
        raise RewriteError("No model is currently available.")

    def _call_llm_conversation(self, messages: list[dict], temperature: float = 1.3) -> str:
        """
        Multi-turn LLM conversation dispatcher supporting Groq, OpenRouter, and Gemini.
        """
        # Step 1: OpenRouter (DeepSeek / Qwen at temperature 1.3 works exceptionally well for de-AI rewriting)
        if self.openrouter_api_key:
            try:
                return self._call_openrouter(messages, temperature=temperature)
            except Exception as or_err:
                logger.warning("OpenRouter conversational call failed: %s. Trying Groq.", or_err)

        # Step 2: Groq key rotation pool
        if GROQ_API_KEYS:
            with _counter_lock:
                start_k_idx = (_groq_request_counter // 5) % len(GROQ_API_KEYS)

            groq_models = [self.groq_model, self.groq_fallback]
            for offset in range(len(GROQ_API_KEYS)):
                current_k_idx = (start_k_idx + offset) % len(GROQ_API_KEYS)
                for g_model in groq_models:
                    try:
                        return self._call_groq_messages(
                            messages,
                            model=g_model,
                            key_idx_override=current_k_idx,
                            temperature=temperature,
                        )
                    except Exception as groq_err:
                        logger.warning("Groq conversational call failed (Key #%d, %s): %s", current_k_idx + 1, g_model, groq_err)

        # Step 3: Gemini fallback
        if GEMINI_API_KEYS:
            try:
                return self._call_gemini_messages(messages, temperature=min(temperature, 1.0))
            except Exception as gemini_err:
                logger.warning("Gemini conversational call failed: %s", gemini_err)

        raise RewriteError("Conversational rewriting failed across all providers.")

    def cross_lingual_rewrite(
        self,
        text: str,
        target_language: str,
        history: Optional[dict] = None,
        temperature: float = 1.3,
    ) -> str:
        """
        Cross-lingual de-AI rewriter from humanize-text methodology.
        Translates while breaking AI statistical fingerprints and carrying multi-turn history.
        """
        system_prompt = "你是一个专业的文案改写专家,精通多语言本地化。"
        user_prompt = f"翻译为{target_language}，去掉 AI 味道，拟人化改写，只输出结果：\n{text}"

        messages = [{"role": "system", "content": system_prompt}]

        if history and "input" in history and "output" in history:
            messages.append({
                "role": "user",
                "content": f"翻译为中文，去掉 AI 味道，拟人化改写，只输出结果：\n{history['input']}",
            })
            messages.append({
                "role": "assistant",
                "content": history["output"],
            })

        messages.append({"role": "user", "content": user_prompt})

        return self._call_llm_conversation(messages, temperature=temperature)

    def rewrite(self, text: str, mode: RewriteMode, level: RewriteLevel, preserve_markdown: bool = False,
                settings: WritingSettings | None = None, structured_ideas: Optional[list[dict[str, Any]]] = None) -> str:
        """
        Rewrite the text using the specified mode and level with calibrated (mode, level) sampling.
        """
        level_val = level.value if hasattr(level, 'value') else int(level)
        temp = get_recommended_temperature(mode, level_val)
        if level_val == 1:
            freq_p, pres_p = 0.0, 0.0
        elif level_val >= 4:
            freq_p, pres_p = 0.2, 0.1
        elif level_val == 3:
            freq_p, pres_p = 0.15, 0.05
        else:
            freq_p, pres_p = 0.1, 0.0

        prompt_kwargs: dict[str, Any] = {}
        if structured_ideas is not None:
            prompt_kwargs["structured_ideas"] = structured_ideas
        system_prompt, user_prompt = build_rewrite_prompt(text, mode, level, preserve_markdown, settings, **prompt_kwargs)
        pass1_result = self._call_llm(
            system_prompt,
            user_prompt,
            temperature=temp,
            frequency_penalty=freq_p,
            presence_penalty=pres_p,
        )

        return extract_final_output(pass1_result)

    def rewrite_sentence_alternatives(
        self,
        sentence: str,
        context: str,
        mode: RewriteMode,
        level: RewriteLevel,
        count: int = 3,
        keywords: Optional[list[str]] = None,
    ) -> list[str]:
        """Generate multiple distinct rewrites for an individual sentence."""
        import json as _json
        system_prompt, user_prompt = build_sentence_alternatives_prompt(
            sentence, context, mode, level, count=count, keywords=keywords
        )
        raw = self._call_llm(
            system_prompt,
            user_prompt,
            temperature=0.85,
            frequency_penalty=0.15,
            presence_penalty=0.05,
        )
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`").lstrip("json").strip()
        try:
            parsed = _json.loads(cleaned)
            if isinstance(parsed, list):
                items = [str(x).strip() for x in parsed if str(x).strip()]
                if items:
                    return items[:count]
        except Exception:
            pass
        lines = [ln.lstrip("-*0123456789. ").strip() for ln in cleaned.splitlines() if ln.strip()]
        return [ln for ln in lines if ln][:count] or [cleaned]

    def editorial_review(
        self,
        original_text: str,
        rewritten_text: str,
        mode: RewriteMode = RewriteMode.NATURAL,
        level: RewriteLevel = RewriteLevel.ULTRA,
        protected_keywords: Optional[list[str]] = None,
    ) -> str:
        """Run a dedicated V5 second-pass editorial review for Advanced/Ultra rewrites."""
        level_map = {1: "light", 2: "balanced", 3: "advanced", 4: "ultra"}
        mode_str = mode.value if hasattr(mode, "value") else str(mode)
        level_str = level_map.get(int(level), "ultra")
        # Map non-primary mode aliases onto V5 writing modes cleanly
        if mode_str not in ("standard", "fluency", "natural", "professional", "academic", "creative"):
            mode_str = "natural"
        messages = build_editorial_review_messages(
            original_text=original_text,
            rewritten_text=rewritten_text,
            mode=mode_str,
            level=level_str,
            protected_keywords=protected_keywords,
        )
        return extract_final_output(
            self._call_llm(
                messages[0]["content"],
                messages[1]["content"],
                temperature=0.3,
                frequency_penalty=0.0,
                presence_penalty=0.0,
            )
        )

    def grammar_polish(self, text: str) -> str:
        """
        Run a surgical grammar-only polish pass without re-smoothing perplexity.
        """
        system_prompt, user_prompt = build_grammar_prompt(text)
        try:
            return self._call_llm(
                system_prompt,
                user_prompt,
                temperature=0.25,
                frequency_penalty=0.0,
                presence_penalty=0.0,
            )
        except RewriteError:
            logger.warning("Grammar polish failed, returning text as-is.")
            return text
