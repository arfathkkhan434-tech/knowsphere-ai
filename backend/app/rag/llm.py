"""LLM provider abstraction.

Supported providers (LLM_PROVIDER):
* none   - no LLM; answers are composed from verbatim retrieved passages.
* openai - any OpenAI-compatible Chat Completions API (OpenAI, Azure-compatible
           gateways, Groq, Together, vLLM, LM Studio...). Set LLM_BASE_URL/LLM_API_KEY.
* ollama - local Ollama server via its OpenAI-compatible endpoint.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass

import httpx

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class LLMError(Exception):
    """Raised for provider failures; message is safe to show to users."""


class LLMNotConfigured(LLMError):
    pass


@dataclass
class LLMResult:
    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass
class StreamDelta:
    text: str = ""
    final: LLMResult | None = None


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class OpenAICompatibleProvider:
    def __init__(self, name: str, base_url: str, api_key: str | None, model: str, settings: Settings,
                 transport: httpx.BaseTransport | None = None):
        self.transport = transport  # injectable for tests
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.s = settings

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _payload(self, messages: list[dict], stream: bool) -> dict:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.s.llm_temperature,
            "max_tokens": self.s.llm_max_tokens,
            "stream": stream,
        }
        if stream:
            payload["stream_options"] = {"include_usage": True}
        return payload

    def _raise_for(self, exc: Exception) -> None:
        if isinstance(exc, httpx.HTTPStatusError):
            code = exc.response.status_code
            if code in (401, 403):
                raise LLMError(f"The {self.name} provider rejected the API credentials.") from exc
            if code == 404:
                raise LLMError(f"Model '{self.model}' was not found on the {self.name} provider.") from exc
            if code == 429:
                raise LLMError(f"The {self.name} provider rate-limited the request.") from exc
            raise LLMError(f"The {self.name} provider returned HTTP {code}.") from exc
        raise LLMError(f"Could not reach the {self.name} provider at {self.base_url}.") from exc

    def generate(self, messages: list[dict]) -> LLMResult:
        try:
            with httpx.Client(timeout=self.s.llm_timeout_seconds, transport=self.transport) as client:
                resp = client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=self._payload(messages, stream=False),
                )
                resp.raise_for_status()
                data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            self._raise_for(exc)
        text = data["choices"][0]["message"].get("content") or ""
        usage = data.get("usage") or {}
        prompt_text = "".join(m["content"] for m in messages)
        return LLMResult(
            text=text,
            model=data.get("model", self.model),
            prompt_tokens=usage.get("prompt_tokens") or _estimate_tokens(prompt_text),
            completion_tokens=usage.get("completion_tokens") or _estimate_tokens(text),
        )

    def stream(self, messages: list[dict]) -> Iterator[StreamDelta]:
        collected: list[str] = []
        usage: dict = {}
        model = self.model
        try:
            with httpx.Client(timeout=self.s.llm_timeout_seconds, transport=self.transport) as client:
                with client.stream(
                    "POST",
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=self._payload(messages, stream=True),
                ) as resp:
                    resp.raise_for_status()
                    for line in resp.iter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        event = json.loads(data)
                        model = event.get("model", model)
                        if event.get("usage"):
                            usage = event["usage"]
                        for choice in event.get("choices") or []:
                            delta = (choice.get("delta") or {}).get("content")
                            if delta:
                                collected.append(delta)
                                yield StreamDelta(text=delta)
        except (httpx.HTTPError, ValueError) as exc:
            self._raise_for(exc)
        text = "".join(collected)
        prompt_text = "".join(m["content"] for m in messages)
        yield StreamDelta(
            final=LLMResult(
                text=text,
                model=model,
                prompt_tokens=usage.get("prompt_tokens") or _estimate_tokens(prompt_text),
                completion_tokens=usage.get("completion_tokens") or _estimate_tokens(text),
            )
        )


def get_llm_provider(settings: Settings | None = None) -> OpenAICompatibleProvider:
    """Return the configured provider or raise LLMNotConfigured with guidance."""
    s = settings or get_settings()
    if s.llm_provider == "openai":
        if not s.llm_api_key:
            raise LLMNotConfigured(
                "LLM_PROVIDER is 'openai' but LLM_API_KEY is not set. Add it to your .env "
                "file to enable AI-generated answers."
            )
        return OpenAICompatibleProvider(
            "openai", s.llm_base_url or "https://api.openai.com/v1", s.llm_api_key, s.llm_model, s
        )
    if s.llm_provider == "ollama":
        return OpenAICompatibleProvider(
            "ollama", f"{s.ollama_base_url.rstrip('/')}/v1", None, s.llm_model, s
        )
    raise LLMNotConfigured(
        "No LLM provider is configured (LLM_PROVIDER=none), so answers show the most "
        "relevant passages from your documents (they may not directly answer the question). Set LLM_PROVIDER to 'openai' or 'ollama' "
        "to enable AI-generated answers."
    )
