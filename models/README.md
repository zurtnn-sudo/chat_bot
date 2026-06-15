# Models — not in git (download separately)

The model **weights** are excluded from this repository (they are far larger than
GitHub's 100 MB-per-file limit). After cloning, fetch them into this `models/`
folder. All three are needed for the full experience (the LLM is required; Whisper
and Piper enable voice — the app still runs without them, just without voice).

| Path | What | Size |
|------|------|------|
| `models/qwen2.5-7b-instruct-q5_k_m.gguf` | Tutor LLM | ~5.2 GB |
| `models/whisper/medium.en/` | Whisper speech-to-text | ~1.5 GB |
| `models/piper/en_US-lessac-medium.onnx` (+ `.onnx.json`) | Piper text-to-speech voice | ~60 MB |

## Fetch them (on a machine with internet)

**1. Tutor LLM** — use the bundled resumable downloader (from the repo root):
```bat
python scripts\fetch_model.py
```
This downloads Qwen2.5-7B-Instruct Q5_K_M to `models\qwen2.5-7b-instruct-q5_k_m.gguf`
(resumable — just re-run if interrupted).

**2. Whisper (speech-to-text)** — needs the backend venv (`faster-whisper` /
`huggingface_hub` installed):
```bat
backend\.venv\Scripts\python.exe -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-medium.en', local_dir='models/whisper/medium.en')"
```

**3. Piper (text-to-speech voice):**
```bat
backend\.venv\Scripts\python.exe -m piper.download_voices en_US-lessac-medium --download-dir models/piper
```

## Notes
- Paths/sizes can be overridden at runtime — see the config table in
  [`../docs/DEVELOPER_GUIDE.md`](../docs/DEVELOPER_GUIDE.md) (`--model-path`,
  `--whisper-model-dir`, `--tts-voice-path`).
- For a fully offline target (no internet), fetch on a connected machine and copy
  the whole project folder — see [`../DEPLOY_OFFLINE.md`](../DEPLOY_OFFLINE.md).
- A different/smaller model works too: drop another GGUF / faster-whisper model /
  Piper voice in and point the config at it.
