from app.config import Settings
from app.llm import ClaudeLLM, GeminiLLM, build_llm
import app.llm as llm_module


def test_provider_selection(monkeypatch):
    def use(**kw):
        monkeypatch.setattr(llm_module, "get_settings", lambda: Settings(**kw))
        return build_llm()

    assert use(anthropic_api_key="", gemini_api_key="") is None
    assert isinstance(use(gemini_api_key="g-key"), GeminiLLM)
    assert isinstance(use(anthropic_api_key="a-key", gemini_api_key="g-key"), ClaudeLLM)
    assert isinstance(use(anthropic_api_key="a-key", gemini_api_key="g-key", llm_provider="gemini"), GeminiLLM)
    assert use(gemini_api_key="g-key", llm_enabled=False) is None


def test_gemini_has_timeout_and_reports_it(monkeypatch):
    import httpx
    import pytest
    from pydantic import BaseModel

    from app.llm import LLMError

    g = GeminiLLM("g-key", "m", "m")
    assert g._client._api_client._http_options.timeout == 120_000

    def hang(**kw):
        raise httpx.ReadTimeout("timed out")
    monkeypatch.setattr(g._client.models, "generate_content", hang)

    class Out(BaseModel):
        x: int

    with pytest.raises(LLMError, match="לא הגיב בזמן"):
        g.structured(purpose="t", model="m", system="s", prompt="p", output=Out)
    with pytest.raises(LLMError):
        g.web_search("p")
