"""
Configuration module for the AI Humanizer backend.
Loads environment variables, defines rewrite modes, levels, and constants.
"""

import os
from enum import Enum
from dotenv import load_dotenv

load_dotenv()

# ── Groq API ────────────────────────────────────────────────────────────────

GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
GROQ_FALLBACK_MODEL: str = os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b")

GROQ_API_KEYS: list[str] = [
    k.strip() for k in [
        os.getenv("GROQ_API_KEY"),
        os.getenv("GROQ_API_KEY2"),
        os.getenv("GROQ_API_KEY3"),
        os.getenv("GROQ_API_KEY4"),
        os.getenv("GROQ_API_KEY5"),
        os.getenv("GROQ_API_KEY6"),
    ] if k and k.strip()
]

# ── Gemini API & Key Pool Configuration ─────────────────────────────────────

GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")

GEMINI_API_KEYS: list[str] = [
    k.strip() for k in [
        os.getenv("GEMINI_API_KEY"),
        os.getenv("GEMINI_API_KEY2"),
        os.getenv("GEMINI_API_KEY3"),
        os.getenv("GEMINI_API_KEY4"),
        os.getenv("GEMINI_API_KEY5"),
    ] if k and k.strip()
]

# ── OpenRouter API Configuration ───────────────────────────────────────────

OPENROUTER_API_KEY: str = os.getenv("OPENROUTER_API", os.getenv("OPENROUTER_API_KEY", ""))
OPENROUTER_MODEL: str = os.getenv("OPENROUTER_MODEL", "deepseek/deepseek-chat")
OPENROUTER_BASE_URL: str = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")

# ── Niutrans API Configuration ──────────────────────────────────────────────

NIUTRANS_API_KEY: str = os.getenv("NIUTRANS_API_KEY", "")

# ── Limits ──────────────────────────────────────────────────────────────────

MIN_INPUT_WORDS: int = 40  # minimum words required for humanization
MAX_INPUT_LENGTH: int = 40_000  # characters (supports 2,000-word docs and Enterprise 5,000-word tier)
MAX_RETRIES: int = 2
API_TIMEOUT: int = 55  # Per attempt, within the client timeout for three attempts.

# ── Hybrid Local NLP / Hugging Face Engine Configuration ────────────────────

def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


HUMANIZER_ENGINE: str = os.getenv("HUMANIZER_ENGINE", "llm").strip().lower()  # llm | local | hybrid
ENABLE_LOCAL_MODELS: bool = _env_bool("ENABLE_LOCAL_MODELS", False)
ENABLE_PEGASUS: bool = _env_bool("ENABLE_PEGASUS", False)
ENABLE_HUMARIN: bool = _env_bool("ENABLE_HUMARIN", True)
ENABLE_VAMSI: bool = _env_bool("ENABLE_VAMSI", True)
MODEL_DEVICE: str = os.getenv("MODEL_DEVICE", "auto").strip().lower()  # auto | cpu | cuda
MODEL_LAZY_LOADING: bool = _env_bool("MODEL_LAZY_LOADING", True)
MAX_LOADED_MODELS: int = max(1, int(os.getenv("MAX_LOADED_MODELS", "1")))
MODEL_CPU_THREADS: int = max(1, int(os.getenv("MODEL_CPU_THREADS", "2")))
MAX_CANDIDATES: int = max(1, int(os.getenv("MAX_CANDIDATES", "5")))
INFERENCE_BATCH_SIZE: int = max(1, int(os.getenv("INFERENCE_BATCH_SIZE", "4")))
MAX_CONCURRENT_INFERENCE: int = max(1, int(os.getenv("MAX_CONCURRENT_INFERENCE", "1")))
DEFAULT_MODE: str = os.getenv("DEFAULT_MODE", "natural").strip().lower()
DEFAULT_INTENSITY: str = os.getenv("DEFAULT_INTENSITY", "advanced").strip().lower()
ENABLE_SEMANTIC_VALIDATION: bool = _env_bool("ENABLE_SEMANTIC_VALIDATION", True)
ENABLE_FACT_VALIDATION: bool = _env_bool("ENABLE_FACT_VALIDATION", True)
ENABLE_GRAMMAR_CHECK: bool = _env_bool("ENABLE_GRAMMAR_CHECK", True)
ENABLE_EDITORIAL_REVIEW: bool = _env_bool("ENABLE_EDITORIAL_REVIEW", True)
SEMANTIC_MODEL: str = os.getenv("SEMANTIC_MODEL", "sentence-transformers/all-MiniLM-L6-v2")

# ── Rewrite Modes ───────────────────────────────────────────────────────────


class RewriteMode(str, Enum):
    # Primary UI Modes
    ADVANCED = "advanced"
    PERSONAL = "personal"
    PARAPHRASE = "paraphrase"
    SEO = "seo"
    STANDARD = "standard"
    FLUENCY = "fluency"
    NATURAL = "natural"
    ACADEMIC = "academic"
    CREATIVE = "creative"

    # Aliases & Legacy Modes
    NATIVE = "native"
    PROFESSIONAL = "professional"
    CASUAL = "casual"
    BUSINESS = "business"
    FRIENDLY = "friendly"
    SIMPLE = "simple"
    FORMAL = "formal"
    CONCISE = "concise"


# ── Rewrite Levels ──────────────────────────────────────────────────────────


class RewriteLevel(int, Enum):
    LIGHT = 1       # Grammar fixes, small wording improvements
    MODERATE = 2    # Sentence restructuring, better transitions, reduced repetition
    ULTRA = 4       # Reconstruct the passage from its ideas
    HEAVY = 3       # Significant restructuring, conversational flow, improved rhythm


# ── Mode Descriptions (used in UI and prompt building) ──────────────────────

MODE_DESCRIPTIONS: dict[str, str] = {
    RewriteMode.ADVANCED: "Rebuild paragraphs around their main ideas",
    RewriteMode.PARAPHRASE: "Restate the same claims in different words",
    RewriteMode.PERSONAL: "Match the author's writing samples",
    RewriteMode.SEO: "Keep search intent and protected keywords",
    RewriteMode.STANDARD: "Natural, idiomatic English as a native speaker would write",
    RewriteMode.FLUENCY: "Clean, fluent, confident, workplace-appropriate language",
    RewriteMode.NATURAL: "Relaxed, conversational, everyday natural language",
    RewriteMode.ACADEMIC: "Scholarly tone with precise vocabulary and formal structure",
    RewriteMode.CREATIVE: "Warm, engaging, approachable, and personable tone",
    RewriteMode.NATIVE: "Natural, idiomatic English as a native speaker would write",
    RewriteMode.PROFESSIONAL: "Clean, confident, workplace-appropriate language",
    RewriteMode.CASUAL: "Relaxed, conversational, everyday language",
    RewriteMode.BUSINESS: "Clear, action-oriented, executive communication style",
    RewriteMode.FRIENDLY: "Warm, approachable, and personable tone",
    RewriteMode.SIMPLE: "Plain English, short sentences, easy to understand",
    RewriteMode.FORMAL: "Respectful, polished, ceremonial or official tone",
    RewriteMode.CONCISE: "Tight, minimal, every word earns its place",
}
