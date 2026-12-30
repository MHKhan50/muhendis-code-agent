"""Minimal local Ollama client with the chat(system, user, max_tokens) shape used across the agents."""

from __future__ import annotations

import json
import os
import urllib.request


class Ollama:
    def __init__(self, model: str = "qwen2.5-coder:7b", host: str | None = None, timeout: int = 300):
        self.model, self.timeout = model, timeout
        self.host = (host or os.environ.get("OLLAMA_HOST", "http://localhost:11434")).rstrip("/")

    def chat(self, system: str, user: str, max_tokens: int = 800) -> str:
        body = {
            "model": self.model,
            "stream": False,
            "options": {"temperature": 0, "num_predict": max_tokens},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        req = urllib.request.Request(
            f"{self.host}/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read())["message"]["content"]
