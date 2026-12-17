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
