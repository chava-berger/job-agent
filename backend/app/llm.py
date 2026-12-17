"""Thin wrapper over the Claude API: structured outputs + per-call cost tracking.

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


class ClaudeLLM:
    def __init__(self, api_key: str, writing_model: str, scoring_model: str, db: Session | None = None):
        import anthropic

        self._anthropic = anthropic
        self._client = anthropic.Anthropic(api_key=api_key, max_retries=2, timeout=120.0)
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
        if self._db is None or usage is None:
            return
        try:
            self._db.add(
                LLMUsage(
                    purpose=purpose,
                    model=model,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cost_usd=estimate_cost(model, usage.input_tokens, usage.output_tokens),
                )
            )
            self._db.commit()
        except Exception:  # cost tracking must never break the request
            log.exception("failed to record LLM usage")
            self._db.rollback()


def build_llm(db: Session | None = None) -> LLM | None:
    s = get_settings()
    if not s.llm_enabled or not s.anthropic_api_key:
        return None
    return ClaudeLLM(s.anthropic_api_key, s.llm_writing_model, s.llm_scoring_model, db)
