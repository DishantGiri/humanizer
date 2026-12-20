"""Tests for the offline simple-word dictionary and Markdown paragraph rewriting fixes."""

from __future__ import annotations

from rewrite_quality import consistency_issue
from services.simple_dictionary import apply_simple_words, load_simple_word_dictionary, normalize_typography


def test_simple_dictionary_loads_and_simplifies_safely():
    dct = load_simple_word_dictionary()
    assert len(dct["phrases"]) >= 30
    assert len(dct["words"]) >= 50

    out = apply_simple_words(
        "Nestled in the valley, the vibrant and bustling city utilizes modern transport. "
        "Keep `utilize` and https://example.com/vibrant intact."
    )
    assert "Set in the valley" in out
    assert "lively" in out
    assert "busy" in out
    assert "uses" in out
    assert "`utilize`" in out
    assert "https://example.com/vibrant" in out
    # Must never produce broken "with across" preposition chains
    assert "with across" not in apply_simple_words("It connects it with different parts of the Terai.")


def test_typography_normalization():
    raw = "It\u2019s a \u201cwell\u2011known\u201d city\u00a0today."
    assert normalize_typography(raw) == 'It\'s a "well-known" city today.'


def test_trailing_space_and_highway_geo_caps_do_not_falsely_reject():
    src = "The Siddhartha Highway connects Butwal with Pokhara, while the Mahendra Highway connects it with the Terai."
    cand = "The Siddhartha and Mahendra highways link Butwal with Pokhara and the Terai.  "
    assert consistency_issue(src, cand, allow_reorder=True) is None


def test_realtime_rewrite_cache_disabled_by_default():
    import cache_limiter
    assert cache_limiter.REWRITE_CACHE_ENABLED is False
    cache_limiter._in_memory_cache.clear()
    cache_limiter.set_cached_rewrite("sample text", "natural", 4, "cached output")
    assert cache_limiter.get_cached_rewrite("sample text", "natural", 4) is None
    assert cache_limiter._in_memory_cache == {}


def test_cloakwriter_csv_1251_entries_loaded_and_respects_keep():
    from services.simple_dictionary import load_cloakwriter_csv
    csv_entries = load_cloakwriter_csv()
    assert len(csv_entries) >= 1200
    assert csv_entries["a multitude of"]["action"] == "Try"
    assert csv_entries["a multitude of"]["plain"] == "many"
    # 'Try' entries simplify automatically; 'Keep' entries are never mutated
    assert apply_simple_words("A multitude of people came.") == "Many people came."
    assert csv_entries["abcd"]["action"] == "Keep"
    assert apply_simple_words("The abcd code stayed.") == "The abcd code stayed."
