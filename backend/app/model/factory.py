"""Connector factory — single place that maps a Config to a ModelConnector.

Shared by the FastAPI app and the eval harness so they always build the runtime
the same way.
"""
from __future__ import annotations

import os

from ..config import Config
from .connector import ModelConnector
from .llamacpp_connector import LlamaCppConnector
from .ollama_connector import OllamaConnector
from .stt_connector import DisabledSTTConnector, FasterWhisperConnector, STTConnector
from .tts_connector import DisabledTTSConnector, PiperConnector, TTSConnector


def _auto_threads() -> int:
    """Token generation is memory-bandwidth bound; on hybrid Intel CPUs (e.g.
    i7-12700: 8 P-cores + 4 E-cores, HT on, 20 logical) using the physical
    P-core count is the sweet spot. Going wider (E-cores + HT) usually doesn't
    help generation and can hurt. Cap at 8."""
    logical = os.cpu_count() or 8
    return max(4, min(8, logical // 2))


def _auto_threads_batch() -> int:
    """Prompt processing IS compute-bound and scales with more cores, so use the
    physical core count (P+E). Cap at 12 (the i7-12700's physical total)."""
    logical = os.cpu_count() or 8
    return max(4, min(12, (logical // 2) + (logical // 4)))


def build_connector(config: Config) -> ModelConnector:
    """Build the text-generation connector for config.runtime (auto-deriving thread
    counts for llamacpp when unset); exits on an unknown runtime."""
    if config.runtime == "ollama":
        return OllamaConnector(config.ollama_url, config.model_name)
    if config.runtime == "llamacpp":
        return LlamaCppConnector(
            model_path=config.model_path,
            n_ctx=config.n_ctx,
            n_threads=config.n_threads or _auto_threads(),
            n_threads_batch=config.n_threads_batch or _auto_threads_batch(),
            n_gpu_layers=config.n_gpu_layers,
            n_workers=config.n_workers,
        )
    raise SystemExit(f"Unsupported runtime: {config.runtime}")


def build_stt_connector(config: Config) -> STTConnector:
    """Build the speech-to-text connector for config.stt_runtime ('off' -> disabled);
    exits on an unknown runtime."""
    if config.stt_runtime == "off":
        return DisabledSTTConnector()
    if config.stt_runtime == "faster-whisper":
        return FasterWhisperConnector(
            model_dir=config.whisper_model_dir,
            device=config.whisper_device,
            compute_type=config.whisper_compute_type,
        )
    raise SystemExit(f"Unsupported stt_runtime: {config.stt_runtime}")


def build_tts_connector(config: Config) -> TTSConnector:
    """Build the text-to-speech connector for config.tts_runtime ('off' -> disabled);
    exits on an unknown runtime."""
    if config.tts_runtime == "off":
        return DisabledTTSConnector()
    if config.tts_runtime == "piper":
        return PiperConnector(voice_path=config.tts_voice_path)
    raise SystemExit(f"Unsupported tts_runtime: {config.tts_runtime}")
