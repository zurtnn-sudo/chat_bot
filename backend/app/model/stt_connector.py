"""Speech-to-text connector (Whisper via faster-whisper / CTranslate2).

Transcribes a learner's spoken audio to English text IN-PROCESS. CTranslate2 does
runtime CPU ISA dispatch, so the stock wheel runs on AVX2-only CPUs (no AVX512
crash like the GGUF runtime). The model loads lazily on first use and a single
asyncio.Lock serializes transcription (CPU-heavy; one decode at a time).

Degrades gracefully: if faster-whisper isn't installed or the model directory is
missing, the connector reports unavailable and the /stt route returns a 503-style
error instead of crashing the server.

The tutor is English-only, so transcription forces language="en"; the resulting
text then flows through the normal /chat safety pipeline.
"""
from __future__ import annotations

import abc
import asyncio
import io
from pathlib import Path
from typing import Optional


class STTConnector(abc.ABC):
    """Abstract speech-to-text interface (transcribe + availability/status)."""

    @abc.abstractmethod
    async def transcribe(self, audio_bytes: bytes) -> str:
        """Return the English transcription of an audio clip (any container the
        bundled ffmpeg can decode: WebM/Opus from the browser, WAV, mp3...)."""

    @abc.abstractmethod
    async def available(self) -> bool:
        """Return True if transcription can run (model loaded successfully)."""
        ...

    @abc.abstractmethod
    async def status(self) -> dict:
        """Return a status dict (runtime, available, model, detail) for /runtime."""
        ...


class FasterWhisperConnector(STTConnector):
    """faster-whisper / CTranslate2 STT, loaded lazily and serialized by a lock."""

    def __init__(self, model_dir: Path, device: str = "cpu", compute_type: str = "int8",
                 beam_size: int = 5):
        self.model_dir = Path(model_dir)
        self.device = device
        self.compute_type = compute_type
        self.beam_size = beam_size
        self._model = None
        self._load_error: Optional[str] = None
        self._lock = asyncio.Lock()

    def _load_sync(self) -> None:
        """Load the Whisper model once (idempotent); record _load_error instead of
        raising if the package or model directory is missing."""
        if self._model is not None or self._load_error is not None:
            return
        try:
            from faster_whisper import WhisperModel
        except Exception as e:  # pragma: no cover
            self._load_error = f"faster-whisper not installed ({e})"
            return
        if not self.model_dir.exists():
            self._load_error = f"whisper model not found: {self.model_dir}"
            return
        try:
            self._model = WhisperModel(str(self.model_dir), device=self.device,
                                       compute_type=self.compute_type)
        except Exception as e:  # pragma: no cover
            self._load_error = f"failed to load whisper model: {e}"

    def _transcribe_sync(self, audio_bytes: bytes) -> str:
        """Blocking transcription (run in a thread); returns the joined segment text."""
        self._load_sync()
        if self._model is None:
            raise RuntimeError(self._load_error or "stt model not loaded")
        # faster-whisper decodes a binary file-like via the bundled ffmpeg (PyAV),
        # so the browser's WebM/Opus blob works without client-side conversion.
        # vad_filter trims silence (helps the hands-free auto-stop recording).
        segments, _info = self._model.transcribe(
            io.BytesIO(audio_bytes), language="en", beam_size=self.beam_size, vad_filter=True,
        )
        return " ".join(seg.text.strip() for seg in segments).strip()

    async def transcribe(self, audio_bytes: bytes) -> str:
        """Transcribe off the event loop, serialized by the lock (one decode at a time)."""
        async with self._lock:
            return await asyncio.to_thread(self._transcribe_sync, audio_bytes)

    async def available(self) -> bool:
        """Lazily load the model and report whether it's ready."""
        async with self._lock:
            await asyncio.to_thread(self._load_sync)
        return self._model is not None

    async def status(self) -> dict:
        """Return runtime/model readiness info for /runtime."""
        ok = await self.available()
        return {
            "runtime": "faster-whisper",
            "available": ok,
            "model": self.model_dir.name,
            "detail": "ready" if ok else (self._load_error or "not loaded"),
        }


class DisabledSTTConnector(STTConnector):
    """Used when stt_runtime == 'off'. Always unavailable."""

    async def transcribe(self, audio_bytes: bytes) -> str:
        """Always raises — STT is disabled."""
        raise RuntimeError("speech-to-text is disabled on this server")

    async def available(self) -> bool:
        """Always False."""
        return False

    async def status(self) -> dict:
        """Report the disabled status."""
        return {"runtime": "off", "available": False, "model": "", "detail": "disabled"}
