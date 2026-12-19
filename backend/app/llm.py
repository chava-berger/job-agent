"""Thin wrapper over the AI provider (Claude or Gemini): structured outputs + per-call cost tracking.

The rest of the app depends only on `LLM.structured(...)`, so tests can swap in a fake.
When no API key is configured `get_llm()` returns None and every service falls back
to deterministic heuristics.
"""

from __future__ import annotations

import logging
from typing import Protocol, TypeVar

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import LLMUsage

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# USD per 1M tokens (input, output). Keep in sync with https://platform.claude.com/docs/en/about-claude/pricing
PRICES: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}


class LLMError(RuntimeError):
    pass


class LLM(Protocol):
    writing_model: str
    scoring_model: str

    def structured(
        self, *, purpose: str, model: str, system: str, prompt: str, output: type[T], max_tokens: int = 8000
    ) -> T: ...


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    pin, pout = PRICES.get(model, (0.0, 0.0))
    return round((input_tokens * pin + output_tokens * pout) / 1_000_000, 6)


def record_usage(db: Session | None, purpose: str, model: str, input_tokens: int, output_tokens: int) -> None:
    if db is None:
        return
    try:
        db.add(LLMUsage(purpose=purpose, model=model, input_tokens=input_tokens, output_tokens=output_tokens,
                        cost_usd=estimate_cost(model, input_tokens, output_tokens)))
        db.commit()
    except Exception:  # cost tracking must never break the request
        log.exception("failed to record LLM usage")
        db.rollback()


class ClaudeLLM:
    def __init__(self, api_key: str, writing_model: str, scoring_model: str, db: Session | None = None):
        import anthropic

        self._anthropic = anthropic
        self._client = anthropic.Anthropic(api_key=api_key, max_retries=2,
                                           timeout=float(get_settings().llm_timeout_seconds))
        self.writing_model = writing_model
        self.scoring_model = scoring_model
        self._db = db

    def structured(self, *, purpose, model, system, prompt, output, max_tokens=8000):
        a = self._anthropic
        try:
            response = self._client.messages.parse(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_format=output,
            )
        except a.AuthenticationError as e:
            raise LLMError("מפתח Claude API לא תקין") from e
        except a.RateLimitError as e:
            raise LLMError("חריגה ממגבלת הקצב של Claude API, נסו שוב בעוד רגע") from e
        except a.APIStatusError as e:
            raise LLMError(f"שגיאת Claude API ({e.status_code})") from e
        except a.APIConnectionError as e:
            raise LLMError("אין חיבור ל-Claude API") from e

        self._record(purpose, model, response.usage)
        if response.stop_reason == "refusal":
            raise LLMError("המודל סירב לבקשה")
        if response.stop_reason == "max_tokens":
            raise LLMError("התשובה נחתכה (max_tokens)")
        if response.parsed_output is None:
            raise LLMError("המודל לא החזיר מבנה תקין")
        return response.parsed_output

    def _record(self, purpose: str, model: str, usage) -> None:
        if usage is not None:
            record_usage(self._db, purpose, model, usage.input_tokens, usage.output_tokens)


def _httpx_timeout():
    import httpx
    return httpx.TimeoutException


def _httpx_error():
    import httpx
    return httpx.HTTPError


class GeminiLLM:
    """Google Gemini via the google-genai SDK, with a Pydantic response schema."""

    def __init__(self, api_key: str, writing_model: str, scoring_model: str, db: Session | None = None):
        from google import genai

        self._genai = genai
        from google.genai import types

        # Without a timeout a stuck request would hold the scan lock forever and every later scan would skip.
        timeout_ms = int(get_settings().llm_timeout_seconds * 1000)
        self._client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=timeout_ms))
        self.writing_model = writing_model
        self.scoring_model = scoring_model
        self._db = db

    def structured(self, *, purpose, model, system, prompt, output, max_tokens=8000):
        from google.genai import errors, types

        try:
            response = self._client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    response_mime_type="application/json",
                    response_schema=output,
                    max_output_tokens=max_tokens,
                ),
            )
        except errors.ClientError as e:
            if e.code in (401, 403) or "API_KEY" in str(e):
                raise LLMError("מפתח Gemini API לא תקין") from e
            if e.code == 429:
                raise LLMError("חריגה ממגבלת הקצב של Gemini API, נסו שוב בעוד רגע") from e
            if e.code == 404:
                raise LLMError(f"המודל {model} לא נמצא ב-Gemini API. בדקו את GEMINI_WRITING_MODEL") from e
            raise LLMError(f"שגיאת Gemini API ({e.code})") from e
        except errors.APIError as e:
            raise LLMError(f"שגיאת Gemini API ({e.code})") from e
        except _httpx_timeout() as e:
            raise LLMError("Gemini API לא הגיב בזמן. ננסה שוב מאוחר יותר") from e
        except (OSError, _httpx_error()) as e:
            raise LLMError("אין חיבור ל-Gemini API") from e

        usage = response.usage_metadata
        if usage is not None:
            record_usage(self._db, purpose, model, usage.prompt_token_count or 0, usage.candidates_token_count or 0)
        parsed = response.parsed
        if isinstance(parsed, output):
            return parsed
        try:  # some responses only carry the JSON text
            return output.model_validate_json(response.text or "")
        except Exception as e:
            raise LLMError("המודל לא החזיר מבנה תקין") from e

    def web_search(self, prompt: str) -> tuple[str, list[str]]:
        """Gemini grounded in Google Search. Returns the answer text and the grounding source URIs."""
        from google.genai import errors, types

        model = self.scoring_model
        try:
            response = self._client.models.generate_content(
                model=model, contents=prompt,
                config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())],
                                                   max_output_tokens=4000),
            )
        except errors.ClientError as e:
            if e.code in (401, 403) or "API_KEY" in str(e):
                raise LLMError("מפתח Gemini API לא תקין") from e
            if e.code == 429:
                raise LLMError("חריגה ממכסת Gemini (כולל חיפוש Google). ננסה שוב בסריקה הבאה") from e
            raise LLMError(f"שגיאת Gemini API ({e.code})") from e
        except errors.APIError as e:
            raise LLMError(f"שגיאת Gemini API ({e.code})") from e
        except _httpx_timeout() as e:
            raise LLMError("Gemini API לא הגיב בזמן. ננסה שוב מאוחר יותר") from e
        except (OSError, _httpx_error()) as e:
            raise LLMError("אין חיבור ל-Gemini API") from e
        usage = response.usage_metadata
        if usage is not None:
            record_usage(self._db, "discovery", model, usage.prompt_token_count or 0, usage.candidates_token_count or 0)
        urls: list[str] = []
        for cand in response.candidates or []:
            meta = cand.grounding_metadata
            for chunk in (meta.grounding_chunks or []) if meta else []:
                if chunk.web and chunk.web.uri:
                    urls.append(chunk.web.uri)
        return response.text or "", urls


def build_llm(db: Session | None = None) -> LLM | None:
    s = get_settings()
    provider = s.active_provider()
    if provider == "anthropic":
        return ClaudeLLM(s.anthropic_api_key, s.llm_writing_model, s.llm_scoring_model, db)
    if provider == "gemini":
        return GeminiLLM(s.gemini_api_key, s.gemini_writing_model, s.gemini_scoring_model, db)
    return None
