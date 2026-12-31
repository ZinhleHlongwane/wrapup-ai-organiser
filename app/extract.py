"""Orchestrates extraction: AI first, validated; rule-based fallback otherwise."""
from __future__ import annotations

from datetime import date

import httpx

from .config import LLMSettings, llm_settings
from .llm import LLMError, call_llm
from .models import Extraction
from .rules import extract_rules
from .validate import ValidationError, validate


def extract(text: str, note_date: date, settings: LLMSettings | None = None, client: httpx.Client | None = None) -> Extraction:
    settings = settings or llm_settings()
    if not settings.enabled:
        result = extract_rules(text, note_date)
        result.ai_error = "No LLM_API_KEY set, used the rule-based extractor."
        return result
    try:
        raw = call_llm(text, note_date, settings, client)
        return validate(raw, text, note_date)
    except (LLMError, ValidationError) as exc:
        result = extract_rules(text, note_date)
        result.ai_error = f"AI step failed ({exc}); used the rule-based extractor."
        return result
