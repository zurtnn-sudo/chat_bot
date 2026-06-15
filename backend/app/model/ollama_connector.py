"""Ollama connector (development runtime).

Talks to a local Ollama server over loopback HTTP. Uses Ollama's structured
output (`format` = JSON schema) for constrained decoding so structured modes
get parseable JSON every time.
"""
from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator

import httpx

from .connector import GenerateOptions, ModelConnector, RuntimeStatus


class OllamaConnector(ModelConnector):
    """Talks to a local Ollama server over HTTP; one generation at a time."""

    def __init__(self, base_url: str, model_name: str, timeout: float = 120.0):
        self.base_url = base_url.rstrip("/")
        self.model_name = model_name
        self.timeout = timeout
        # Serialize generations for parity with the in-process runtime.
        self._lock = asyncio.Lock()

    async def generate(self, prompt: str, options: GenerateOptions) -> str:
        """Return a full completion, serialized behind the lock."""
        async with self._lock:
            return await self._generate(prompt, options)

    async def _generate(self, prompt: str, options: GenerateOptions) -> str:
        """POST the prompt to /api/generate (non-streaming) and return the response
        text; passes response_format through as Ollama's `format` for JSON output."""
        payload = {
            "model": self.model_name,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": options.temperature,
                "num_predict": options.max_tokens,
            },
        }
        if options.stop:
            payload["options"]["stop"] = options.stop
        if options.response_format is not None:
            # Ollama accepts a JSON schema object in `format` for constrained output.
            payload["format"] = options.response_format

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(f"{self.base_url}/api/generate", json=payload)
            resp.raise_for_status()
            data = resp.json()
            return data.get("response", "")

    async def generate_stream(self, prompt: str, options: GenerateOptions) -> AsyncIterator[str]:
        """Stream completion deltas from /api/generate (NDJSON lines), holding the
        lock for the duration so generations stay serialized."""
        payload = {
            "model": self.model_name,
            "prompt": prompt,
            "stream": True,
            "options": {"temperature": options.temperature, "num_predict": options.max_tokens},
        }
        if options.stop:
            payload["options"]["stop"] = options.stop
        if options.response_format is not None:
            payload["format"] = options.response_format

        async with self._lock:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream("POST", f"{self.base_url}/api/generate", json=payload) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        data = json.loads(line)
                        chunk = data.get("response")
                        if chunk:
                            yield chunk
                        if data.get("done"):
                            break

    async def check_model_available(self) -> bool:
        """Return True if the server is up and the configured model is pulled
        (accepts an exact or prefix tag match); False on any error."""
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{self.base_url}/api/tags")
                resp.raise_for_status()
                tags = resp.json().get("models", [])
                names = {m.get("name", "") for m in tags}
                # Accept exact or prefix match (e.g. "qwen2.5:7b-instruct" vs "...-q5_k_m").
                return any(n == self.model_name or n.startswith(self.model_name) for n in names)
        except Exception:
            return False

    async def get_runtime_status(self) -> RuntimeStatus:
        """Report whether the server is reachable and the model is pulled, so the
        client can distinguish 'server down' from 'model not pulled'."""
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                await client.get(f"{self.base_url}/api/tags")
            server_up = True
        except Exception:
            server_up = False

        if not server_up:
            return RuntimeStatus("ollama", False, self.model_name, "Ollama server not reachable")

        model_ok = await self.check_model_available()
        detail = "ready" if model_ok else f"model '{self.model_name}' not pulled"
        return RuntimeStatus("ollama", model_ok, self.model_name, detail)
