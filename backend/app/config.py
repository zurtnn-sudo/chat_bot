"""Runtime configuration for the tutor sidecar.

Values come from CLI args / environment so Electron can pass the chosen port,
database path, and content directory at launch. All defaults are safe for
standalone development (run the backend without Electron).
"""
from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from pathlib import Path

# backend/app/config.py -> repo root is two parents up from this file's package.
_REPO_ROOT = Path(__file__).resolve().parents[2]

_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def validate_bind_host(host: str, allow_lan: bool) -> str:
    """Loopback always allowed. A non-loopback bind (LAN/0.0.0.0) is refused
    unless explicitly opted in, so the server is never exposed by accident.
    Access is still gated by the per-user bearer token."""
    if host in _LOOPBACK:
        return host
    if not allow_lan:
        raise SystemExit(
            f"Refusing to bind to non-loopback host {host!r} without opt-in. "
            "Set --allow-lan (or TUTOR_ALLOW_LAN=1) to serve on the LAN. "
            "All data routes require an auth token; keep this on a trusted, isolated network."
        )
    return host


def _env_int(name: str, default: int) -> int:
    """Read an int from the environment, falling back to `default` if the var is
    unset or not a valid integer (so a bad env value never crashes startup)."""
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Config:
    """Immutable runtime settings for the sidecar (server bind, DB, model
    runtimes, speech, and access-control limits). Built once by load_config()."""
    host: str = "127.0.0.1"          # SECURITY: never bind 0.0.0.0
    port: int = 8765
    db_path: Path = _REPO_ROOT / "backend" / "var" / "tutor.db"
    db_url: str = ""                 # explicit DB URL; empty -> derive sqlite from db_path
    content_dir: Path = _REPO_ROOT / "content"

    # Model runtime
    runtime: str = "llamacpp"        # "ollama" | "llamacpp"
    model_name: str = "qwen2.5:7b-instruct"
    ollama_url: str = "http://127.0.0.1:11434"

    # llama-cpp-python (runtime == "llamacpp"): in-process GGUF.
    model_path: Path = _REPO_ROOT / "models" / "qwen2.5-7b-instruct-q5_k_m.gguf"
    n_ctx: int = 4096
    n_threads: int = 0               # 0 -> auto (tuned per CPU in model.factory)
    n_threads_batch: int = 0         # 0 -> auto (more cores for prompt processing)
    n_gpu_layers: int = 0            # 0 -> CPU-only; set high to offload to GPU
    n_workers: int = 1               # parallel model instances (raise on a GPU server with VRAM)

    # Speech-to-text (Whisper via faster-whisper / CTranslate2). CT2 does runtime
    # CPU ISA dispatch, so the stock wheel runs on AVX2-only CPUs (no AVX512 crash).
    # whisper_model_dir is a CTranslate2 model directory under models/.
    stt_runtime: str = "faster-whisper"   # "faster-whisper" | "off"
    whisper_model_dir: Path = _REPO_ROOT / "models" / "whisper" / "medium.en"
    whisper_device: str = "cpu"           # "cpu" | "cuda"
    whisper_compute_type: str = "int8"    # int8 -> fast + small on CPU

    # Text-to-speech (Piper, ONNX; espeak-ng phonemizer is bundled in the wheel).
    # tts_voice_path is an .onnx voice (its .onnx.json sits next to it) under models/.
    tts_runtime: str = "piper"            # "piper" | "off"
    tts_voice_path: Path = _REPO_ROOT / "models" / "piper" / "en_US-lessac-medium.onnx"

    # Safety
    enable_borderline_classifier: bool = True

    # LAN serving + access control
    allow_lan: bool = False          # must be true to bind a non-loopback host
    max_request_bytes: int = 65536   # reject larger request bodies (413)
    max_audio_bytes: int = 10 * 1024 * 1024  # /stt upload cap (audio >> text)
    rate_limit_per_min: int = 120    # per-IP general request cap
    auth_rate_limit_per_min: int = 10  # per-IP cap on /auth/* (brute-force guard)

    @property
    def database_url(self) -> str:
        """Resolved SQLAlchemy URL. Explicit db_url wins (e.g. MySQL on the LAN
        server); otherwise derive a SQLite URL from db_path for local dev/eval."""
        return self.db_url or f"sqlite:///{Path(self.db_path).as_posix()}"


def load_config() -> Config:
    """Build a Config from CLI args and environment (CLI wins, then env, then the
    dataclass defaults). Validates the bind host so a LAN bind needs --allow-lan."""
    parser = argparse.ArgumentParser(description="English Tutor backend sidecar")
    parser.add_argument("--host", default=os.environ.get("TUTOR_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("TUTOR_PORT", "8765")))
    parser.add_argument("--db", default=os.environ.get("TUTOR_DB"))
    parser.add_argument("--db-url", default=os.environ.get("TUTOR_DB_URL"))
    parser.add_argument("--content", default=os.environ.get("TUTOR_CONTENT"))
    parser.add_argument("--runtime", default=os.environ.get("TUTOR_RUNTIME", "ollama"))
    parser.add_argument("--model", default=os.environ.get("TUTOR_MODEL", "qwen2.5:7b-instruct"))
    parser.add_argument("--ollama-url", default=os.environ.get("TUTOR_OLLAMA_URL", "http://127.0.0.1:11434"))
    parser.add_argument("--model-path", default=os.environ.get("TUTOR_MODEL_PATH"))
    parser.add_argument("--n-ctx", type=int, default=int(os.environ.get("TUTOR_N_CTX", "4096")))
    parser.add_argument("--n-threads", type=int, default=int(os.environ.get("TUTOR_N_THREADS", "0")))
    parser.add_argument("--n-threads-batch", type=int, default=int(os.environ.get("TUTOR_N_THREADS_BATCH", "0")))
    parser.add_argument("--n-gpu-layers", type=int, default=int(os.environ.get("TUTOR_N_GPU_LAYERS", "0")))
    parser.add_argument("--n-workers", type=int, default=int(os.environ.get("TUTOR_N_WORKERS", "1")))
    parser.add_argument("--stt-runtime", default=os.environ.get("TUTOR_STT_RUNTIME", "faster-whisper"))
    parser.add_argument("--whisper-model-dir", default=os.environ.get("TUTOR_WHISPER_MODEL_DIR"))
    parser.add_argument("--whisper-device", default=os.environ.get("TUTOR_WHISPER_DEVICE", "cpu"))
    parser.add_argument("--whisper-compute-type", default=os.environ.get("TUTOR_WHISPER_COMPUTE_TYPE", "int8"))
    parser.add_argument("--tts-runtime", default=os.environ.get("TUTOR_TTS_RUNTIME", "piper"))
    parser.add_argument("--tts-voice-path", default=os.environ.get("TUTOR_TTS_VOICE_PATH"))
    parser.add_argument("--allow-lan", action="store_true",
                        default=os.environ.get("TUTOR_ALLOW_LAN", "").lower() in ("1", "true", "yes"))
    # parse_known_args so uvicorn-style extra args don't crash us.
    args, _ = parser.parse_known_args()

    defaults = Config()
    db_path = Path(args.db) if args.db else defaults.db_path
    content_dir = Path(args.content) if args.content else defaults.content_dir
    model_path = Path(args.model_path) if args.model_path else defaults.model_path
    whisper_model_dir = Path(args.whisper_model_dir) if args.whisper_model_dir else defaults.whisper_model_dir
    tts_voice_path = Path(args.tts_voice_path) if args.tts_voice_path else defaults.tts_voice_path

    # Deliberate bind: loopback by default; non-loopback (LAN) requires --allow-lan.
    host = validate_bind_host(args.host, args.allow_lan)

    return Config(
        host=host,
        port=args.port,
        db_path=db_path,
        db_url=args.db_url or "",
        content_dir=content_dir,
        runtime=args.runtime,
        model_name=args.model,
        ollama_url=args.ollama_url,
        model_path=model_path,
        n_ctx=args.n_ctx,
        n_threads=args.n_threads,
        n_threads_batch=args.n_threads_batch,
        n_gpu_layers=args.n_gpu_layers,
        n_workers=args.n_workers,
        stt_runtime=args.stt_runtime,
        whisper_model_dir=whisper_model_dir,
        whisper_device=args.whisper_device,
        whisper_compute_type=args.whisper_compute_type,
        tts_runtime=args.tts_runtime,
        tts_voice_path=tts_voice_path,
        allow_lan=args.allow_lan,
        max_request_bytes=_env_int("TUTOR_MAX_REQUEST_BYTES", defaults.max_request_bytes),
        max_audio_bytes=_env_int("TUTOR_MAX_AUDIO_BYTES", defaults.max_audio_bytes),
        rate_limit_per_min=_env_int("TUTOR_RATE_LIMIT_PER_MIN", defaults.rate_limit_per_min),
        auth_rate_limit_per_min=_env_int("TUTOR_AUTH_RATE_LIMIT_PER_MIN", defaults.auth_rate_limit_per_min),
    )
