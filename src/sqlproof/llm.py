"""Minimal client for any OpenAI-compatible chat endpoint (stdlib only).

Works with hosted APIs and local servers alike: Ollama, LM Studio, vLLM,
llama.cpp, OpenRouter, Groq.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol

from .errors import SqlProofError


class ChatModel(Protocol):
    """Anything that turns a system + user prompt into text."""

    @property
    def name(self) -> str: ...

    def complete(self, system: str, user: str) -> str: ...


@dataclass(slots=True)
class OpenAICompatible:
    base_url: str
    model: str
    api_key: str | None = None
    timeout: float = 90.0

    @property
    def name(self) -> str:
        return self.model

    def complete(self, system: str, user: str) -> str:
        body = json.dumps(
            {
                "model": self.model,
                "temperature": 0.7,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            }
        ).encode()
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(
            self.base_url.rstrip("/") + "/chat/completions", data=body, headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                payload = json.load(resp)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise SqlProofError(f"model request failed: {exc}") from exc
        try:
            return payload["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise SqlProofError("model returned an unexpected response shape") from exc


def from_env(env: dict[str, str] | None = None) -> ChatModel | None:
    """``SQLPROOF_MODEL`` enables the model; ``SQLPROOF_BASE_URL`` / ``SQLPROOF_API_KEY`` configure it."""
    env = dict(os.environ if env is None else env)
    model = env.get("SQLPROOF_MODEL")
    if not model:
        return None
    return OpenAICompatible(
        base_url=env.get("SQLPROOF_BASE_URL", "https://api.openai.com/v1"),
        model=model,
        api_key=env.get("SQLPROOF_API_KEY") or env.get("OPENAI_API_KEY"),
    )
