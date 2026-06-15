"""Text-to-speech connector (Piper, ONNX).

Synthesizes the tutor's English text to a WAV byte string IN-PROCESS. Piper runs
on onnxruntime (runtime CPU dispatch, no AVX512 issue) and bundles its espeak-ng
phonemizer in the wheel, so nothing extra needs installing on Windows. The voice
loads lazily on first use; an asyncio.Lock serializes synthesis.

Degrades gracefully: if piper-tts isn't installed or the voice file is missing,
the connector reports unavailable and the /tts route returns an error instead of
crashing. Only already-post-filtered tutor text is ever spoken.
"""
from __future__ import annotations

import abc
import asyncio
import io
import wave
from pathlib import Path
from typing import Optional

# Guard against pathological input (a runaway model reply); Piper is fast but
# there's no reason to synthesize an essay for a spoken reply.
_MAX_CHARS = 2000


class TTSConnector(abc.ABC):
    """Abstract text-to-speech interface (synthesize + availability/status)."""

    @abc.abstractmethod
    async def synthesize(self, text: str) -> bytes:
        """Return WAV (RIFF) bytes speaking `text`."""

    @abc.abstractmethod
    async def available(self) -> bool:
        """Return True if synthesis can run (voice loaded successfully)."""
        ...

    @abc.abstractmethod
    async def status(self) -> dict:
        """Return a status dict (runtime, available, model, detail) for /runtime."""
        ...


class PiperConnector(TTSConnector):
    """Piper (ONNX) TTS, voice loaded lazily and serialized by a lock."""

    def __init__(self, voice_path: Path):
        self.voice_path = Path(voice_path)
        self._voice = None
        self._load_error: Optional[str] = None
        self._lock = asyncio.Lock()

    def _load_sync(self) -> None:
        """Load the Piper voice once (idempotent); record _load_error instead of
        raising if the package or voice file is missing."""
        if self._voice is not None or self._load_error is not None:
            return
        try:
            from piper import PiperVoice
        except Exception as e:  # pragma: no cover
            self._load_error = f"piper-tts not installed ({e})"
            return
        if not self.voice_path.exists():
            self._load_error = f"tts voice not found: {self.voice_path}"
            return
        try:
            # espeak_data_dir defaults to the bundled piper/espeak-ng-data.
            self._voice = PiperVoice.load(str(self.voice_path))
        except Exception as e:  # pragma: no cover
            self._load_error = f"failed to load piper voice: {e}"

    def _synthesize_sync(self, text: str) -> bytes:
        """Blocking synthesis (run in a thread); trims/caps input and returns WAV bytes."""
        self._load_sync()
        if self._voice is None:
            raise RuntimeError(self._load_error or "tts voice not loaded")
        clean = (text or "").strip()[:_MAX_CHARS]
        if not clean:
            clean = "..."
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            self._voice.synthesize_wav(clean, wf)
        return buf.getvalue()

    async def synthesize(self, text: str) -> bytes:
        """Synthesize off the event loop, serialized by the lock (one at a time)."""
        async with self._lock:
            return await asyncio.to_thread(self._synthesize_sync, text)

    async def available(self) -> bool:
        """Lazily load the voice and report whether it's ready."""
        async with self._lock:
            await asyncio.to_thread(self._load_sync)
        return self._voice is not None

    async def status(self) -> dict:
        """Return runtime/voice readiness info for /runtime."""
        ok = await self.available()
        return {
            "runtime": "piper",
            "available": ok,
            "model": self.voice_path.stem,
            "detail": "ready" if ok else (self._load_error or "not loaded"),
        }


class DisabledTTSConnector(TTSConnector):
    """Used when tts_runtime == 'off'. Always unavailable."""

    async def synthesize(self, text: str) -> bytes:
        """Always raises — TTS is disabled."""
        raise RuntimeError("text-to-speech is disabled on this server")

    async def available(self) -> bool:
        """Always False."""
        return False

    async def status(self) -> dict:
        """Report the disabled status."""
        return {"runtime": "off", "available": False, "model": "", "detail": "disabled"}
