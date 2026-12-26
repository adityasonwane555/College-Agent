"""
BUDDY AI 2.0 — Multi-Model Orchestration & Offline AI Tests
Verifies adaptive routing, offline execution without cloud dependencies,
circuit-breaker tripping, and factual grounding checks.
"""

import pytest
from app.agent.router import adaptive_router, classify_query_intent, QueryIntent
from app.services.unified_provider import provider_manager
from app.agent.grounding import verify_response_grounding


def test_query_intent_classification():
    assert classify_query_intent("Hello Buddy, good morning!") == QueryIntent.GREETING
    assert classify_query_intent("When is the APCOER robotics innovation day event?") == QueryIntent.DIRECT_COLLEGE_FACT
    assert classify_query_intent("What is the current stock price of Apple today?") == QueryIntent.CURRENT_EVENT
    assert classify_query_intent("Explain how a transformer neural network works") == QueryIntent.GENERAL_KNOWLEDGE


@pytest.mark.asyncio
async def test_offline_routing_greeting():
    res = await adaptive_router.route("hello buddy", session_history=[], force_offline=True)
    assert res is not None
    assert "namaste" in res["response"].lower() or "hello" in res["response"].lower() or "welcome" in res["response"].lower()
    assert res["is_offline"] is True


@pytest.mark.asyncio
async def test_offline_current_event_limitation():
    # In offline mode, live current news must acknowledge limitation instead of hallucinating
    res = await adaptive_router.route("What is today's current live news in Pune?", session_history=[], force_offline=True)
    assert res is not None
    assert "offline mode" in res["response"].lower()
    assert res["is_offline"] is True


def test_factual_grounding_contradiction_detection():
    verified_facts = [
        {
            "content": "APCOER Robotics Innovation Day 2026 takes place on 18 December 2026.",
            "metadata": {
                "title": "APCOER Robotics Innovation Day 2026",
                "date": "18 December 2026",
                "venue": "Main Auditorium"
            }
        }
    ]

    # Model hallucinates an old/wrong date "15 December 2026"
    hallucinated_text = "The APCOER Robotics Innovation Day 2026 will be held on 15 December 2026 in the auditorium."
    grounded_text, corrections = verify_response_grounding(hallucinated_text, verified_facts)

    assert len(corrections) >= 1
    assert "18 December 2026" in grounded_text
    assert "15 December 2026" not in grounded_text


def test_circuit_breaker():
    provider_manager.trip_breaker("gemini", cooldown_seconds=10.0)
    assert provider_manager.is_breaker_open("gemini") is True


def test_provider_and_model_helpers():
    from backend.app.services.unified_provider import is_registered_provider
    from backend.app.services.ollama_service import is_qwen_model
    from backend.app.config import is_local_only_mode, get_stt_config_summary

    assert is_registered_provider("gemini") is True
    assert is_registered_provider("groq") is True
    assert is_registered_provider("unknown_ai") is False
    assert is_qwen_model("qwen2.5:3b") is True
    assert is_qwen_model("mistral") is False
    assert isinstance(is_local_only_mode(), bool)
    assert "model" in get_stt_config_summary()




def test_get_gemini_status_keys():
    from app.services.gemini_service import get_gemini_status
    st = get_gemini_status()
    assert isinstance(st, dict)
    assert "available" in st or "enabled" in st or "model" in st


def test_gemini_cooldown_helpers():
    from app.services.gemini_service import (
        set_rate_limit_cooldown,
        reset_gemini_quota,
        get_gemini_remaining_cooldown,
        is_gemini_rate_limited,
    )
    set_rate_limit_cooldown(5.0)
    assert is_gemini_rate_limited() is True
    assert get_gemini_remaining_cooldown() > 0.0
    reset_gemini_quota()
    assert is_gemini_rate_limited() is False
    assert get_gemini_remaining_cooldown() == 0.0


def test_config_safe_summary_masks_keys():
    from app.config import settings
    summary = settings.get_safe_summary()
    assert "active_provider" in summary
    assert "GEMINI_API_KEY" not in summary
    assert "GROQ_API_KEY" not in summary


def test_groq_cooldown_helpers():
    from app.services.groq_service import (
        set_rate_limit_cooldown,
        reset_groq_quota,
        get_groq_remaining_cooldown,
        is_groq_rate_limited,
    )
    set_rate_limit_cooldown(5.0)
    assert is_groq_rate_limited() is True
    assert get_groq_remaining_cooldown() > 0.0
    reset_groq_quota()
    assert is_groq_rate_limited() is False
    assert get_groq_remaining_cooldown() == 0.0


def test_format_provider_health_summary():
    from app.services.unified_provider import ProviderHealth, format_provider_health_summary
    assert "No provider" in format_provider_health_summary({})
    hmap = {
        "gemini": ProviderHealth(provider="gemini", is_available=True, model_name="g"),
        "groq": ProviderHealth(provider="groq", is_available=False, model_name="q"),
    }
    summary = format_provider_health_summary(hmap)
    assert "gemini: UP" in summary
    assert "groq: DOWN" in summary


def test_is_qwen_model_empty():
    from app.services.ollama_service import is_qwen_model
    assert is_qwen_model("") is False
    assert is_qwen_model("Qwen2.5:7b") is True


def test_provider_reset_breaker():
    provider_manager.trip_breaker("groq", cooldown_seconds=30.0)
    assert provider_manager.is_breaker_open("groq") is True
    provider_manager.reset_breaker("groq")
    assert provider_manager.is_breaker_open("groq") is False


def test_get_groq_status_keys():
    from app.services.groq_service import get_groq_status
    st = get_groq_status()
    assert isinstance(st, dict)
    assert "available" in st or "enabled" in st or "model" in st
