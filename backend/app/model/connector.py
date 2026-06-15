"""ModelConnector abstraction.

The tutor engine depends ONLY on this interface, so swapping Ollama (dev) for
llama.cpp (prod) requires no engine changes. `response_format` carries a JSON
schema for constrained decoding; each connector maps it to its native mechanism
(Ollama `format`, llama.cpp GBNF grammar).
"""
from __future__ import annotations

import abc
from dataclasses import dataclass
from typing import AsyncIterator, Optional


@dataclass
class GenerateOptions:
    """Decoding parameters for one generation, runtime-agnostic."""
    max_tokens: int = 512
    temperature: float = 0.3
    response_format: Optional[dict] = None  # JSON schema for constrained decoding
    stop: Optional[list] = None


@dataclass
class RuntimeStatus:
    """Health snapshot of a model runtime, surfaced by /runtime."""
    runtime: str
    available: bool
    model: str
    detail: str = ""


class ModelConnector(abc.ABC):
    """Abstract interface every model runtime implements; the only model
    dependency the tutor engine has."""

    @abc.abstractmethod
    async def generate(self, prompt: str, options: GenerateOptions) -> str:
        """Return the model's text completion for a single prompt."""

    def generate_stream(self, prompt: str, options: GenerateOptions) -> AsyncIterator[str]:
        """Yield text deltas as they are generated. Override in subclasses.

        Returns an async iterator of string chunks. The base raises so a
        connector that doesn't support streaming fails loudly rather than
        silently falling back.
        """
        raise NotImplementedError("streaming not supported by this connector")

    @abc.abstractmethod
    async def check_model_available(self) -> bool:
        """Return True if the model is loaded/reachable and ready to generate."""
        ...

    @abc.abstractmethod
    async def get_runtime_status(self) -> RuntimeStatus:
        """Return a RuntimeStatus snapshot for the /runtime endpoint."""
        ...

    def available_slots(self) -> int:
        """Number of generations that can start right now without queuing.
        Default 1 (no pool); the llama.cpp pool reports its free-worker count so
        the engine can tell the client it's queued when all workers are busy."""
        return 1
