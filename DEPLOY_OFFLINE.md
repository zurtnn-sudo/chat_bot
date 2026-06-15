# Offline Deployment Guide (Windows 11, no internet)

This project is designed to be deployed by **copying the whole `CHAT_BOT` folder** to a
target machine that has **no internet connection**. Every installer and Python package is
bundled in [`dependency_programe/`](dependency_programe/) — nothing is downloaded at runtime.

Target requirements: Windows 11, 64-bit, a CPU with **AVX2** (Intel 12th-gen and similar),
and ~11 GB free disk (LLM ~5.4 GB + Whisper speech model ~1.5 GB). A microphone is needed
for voice input.

---

## What's bundled

| Folder | Contents | Needed by |
|--------|----------|-----------|
| `dependency_programe/python/` | Python 3.10.11 (64-bit) installer | Backend |
| `dependency_programe/wheels/` | 56 Python wheels incl. the **AVX2** `llama-cpp-python` + voice libs | Backend |
| `dependency_programe/node/` | Node.js v24.13.0 installer | Desktop client only |
| `models/qwen2.5-7b-instruct-q5_k_m.gguf` | the tutor LLM (~5.4 GB) | Backend |
| `models/whisper/medium.en/` | Whisper speech-to-text model (~1.5 GB) | Voice input |
| `models/piper/` | Piper text-to-speech voice (~60 MB, `.onnx` + `.onnx.json`) | Voice output |
| `backend/` | FastAPI server + `requirements.txt` | Backend |
| `electron/` | React 19 + Vite desktop client (with `node_modules/` + `dist/`) | Client |

> **Important:** copy the **entire** `CHAT_BOT` folder, including everything under `models/`
> and `electron/node_modules/`. Those cannot be re-downloaded offline.

---

## Part A — Backend server (required)

1. Copy the `CHAT_BOT` folder to the target machine (e.g. `C:\CHAT_BOT`).
   - **Tip:** a `backend\.venv` from the build PC is *not* portable (it hard-codes
     that PC's Python path). It's fine to copy it — `setup_offline.bat` detects a
     venv that can't run here and rebuilds it — but you can also just delete
     `backend\.venv` before copying to keep the bundle smaller.
2. Double-click **`setup_offline.bat`** (in the `CHAT_BOT` root).
   - If Python 3.10 is missing it launches the bundled installer — **tick
     "Add python.exe to PATH"**, finish, then run `setup_offline.bat` again.
   - It creates (or rebuilds) `backend\.venv` and installs all packages from the
     bundled wheels with `pip --no-index` (zero internet).
3. Double-click **`run_server.bat`** to start the tutor.
   - Serves on `http://127.0.0.1:8765` for this machine only.
   - First model load takes ~15 s; leave the window open while using the app.

The database is **SQLite by default** (created at `backend\var\tutor.db`) — no database
server to install. The first account you register becomes the **admin**.

---

## Part B — Desktop client (optional, for the nice UI)

The client is a thin Electron app that talks to the backend over HTTP.

1. Install Node.js from `dependency_programe\node\node-v24.13.0-x64.msi` (only if `node`
   isn't already present). The backend does **not** need this.
2. In a terminal:
   ```
   cd C:\CHAT_BOT\electron
   npm start
   ```
   This works offline because `node_modules\` and the built `dist\` were copied with the
   folder. (If you changed the UI source, rebuild with `npm run build` first — also offline,
   as long as `node_modules\` is present.)
3. In the client's login screen, set the **Server URL** to `http://127.0.0.1:8765`
   (or the server's LAN address — see below), then register / log in.

> You can also use the tutor without Electron: start `run_server.bat` and open the API at
> `http://127.0.0.1:8765` from any HTTP client.

---

## Part C — Serving to other machines on an isolated LAN (optional)

To let other PCs on a **trusted, internet-isolated** LAN connect to one server box:

1. On the server, instead of `run_server.bat`, run from `backend\`:
   ```
   .venv\Scripts\python.exe -m app.main --runtime llamacpp --host 0.0.0.0 --allow-lan --port 8765
   ```
   (`--allow-lan` is required on purpose — the server refuses non-loopback binds otherwise.)
2. Allow the port through Windows Firewall on the server (private network).
3. On each client, set the **Server URL** to `http://<server-LAN-IP>:8765`.

All data routes require the per-user token you get at login. Traffic is plain HTTP — this is
intended for a trusted isolated LAN only (no TLS). See [`docs/SAFETY.md`](docs/SAFETY.md).

To use **MySQL/MariaDB** instead of SQLite on the server, set `TUTOR_DB_URL`, e.g.
`set TUTOR_DB_URL=mysql+pymysql://user:pass@host:3306/tutor` before launching. (MySQL is
not bundled — install MariaDB separately if you need it; SQLite needs nothing.)

---

## Part D — Voice (speech in / speech out)

Voice works automatically once the backend is running and the voice models are present under
`models/whisper/` and `models/piper/` — no extra setup. The first time each is used it loads
(Whisper medium.en takes a few seconds on CPU).

In the desktop client:
- **🎤 (composer)** — tap to talk; your speech is transcribed into the text box to review, then Send.
- **🎧 (top bar)** — *hands-free conversation*: tap it on, then tap 🎤 and just speak. Your words
  are transcribed, auto-sent, and the tutor's reply is **spoken back**. Recording auto-stops after
  ~1.5 s of silence (or tap 🎤 again).
- **🔊 (on a tutor reply)** — tap to hear any reply read aloud.

The mic/speaker buttons appear only if the server reports the models are available (`GET /runtime`
shows `stt` / `tts`). Speech-to-text forces English and the transcribed text passes through the
same safety filters as typed input; only already-filtered tutor text is ever spoken.

To run the server **without** voice (e.g. no mic / save memory): set `TUTOR_STT_RUNTIME=off` and/or
`TUTOR_TTS_RUNTIME=off` before launching. Voice runs on CPU; to use a GPU set `TUTOR_WHISPER_DEVICE=cuda`.

---

## Troubleshooting

- **`0xc000001d` / app crashes on model load** — the wrong `llama-cpp-python` got installed
  (an AVX512 build on a non-AVX512 CPU). Reinstall the bundled AVX2 wheel:
  ```
  backend\.venv\Scripts\python.exe -m pip install --no-index --find-links dependency_programe\wheels --force-reinstall llama-cpp-python
  ```
- **Port 8765 already in use** — pass `--port 8770` (or any free port) to the server and use
  the same port in the client's Server URL.
- **"Failed to fetch" in the client** — confirm the backend window is running and the Server
  URL/port match exactly.
- **Mic buttons don't appear** — the voice models are missing or didn't load. Check
  `http://127.0.0.1:8765/runtime` (the `stt`/`tts` entries show `available` + a `detail` reason),
  and confirm `models/whisper/medium.en/` and `models/piper/*.onnx` were copied.
- **No microphone / "Mic blocked"** — Windows mic privacy setting or no input device. Allow
  microphone access for desktop apps in Windows Settings.
- **`setup_offline.bat` can't find Python after install** — close the window and run it again
  so the new PATH is loaded, or reboot.
- **`*** Dependency install FAILED ***` with `No Python at 'C:\Users\...\python.exe'`** — the
  `backend\.venv` was copied from another PC/user and points at a Python path that doesn't exist
  here. The current `setup_offline.bat` rebuilds it automatically; if you have an older copy of the
  script, run `rmdir /s /q backend\.venv` once, then `setup_offline.bat` again.

---

## Rebuilding the bundle (on a machine WITH internet)

If you ever need to regenerate the offline bundle:

```bat
:: 1. standard + voice wheels (run from backend\ with the 3.10 venv)
.venv\Scripts\python.exe -m pip download --only-binary=:all: --python-version 310 ^
    --implementation cp --platform win_amd64 ^
    fastapi==0.136.3 uvicorn==0.48.0 pydantic==2.13.4 httpx==0.28.1 SQLAlchemy==2.0.50 ^
    PyMySQL==1.2.0 lingua-language-detector==2.1.1 numpy==2.2.6 diskcache==5.6.3 Jinja2==3.1.6 ^
    python-multipart==0.0.32 faster-whisper==1.2.1 ctranslate2==4.8.0 av==17.1.0 ^
    onnxruntime==1.23.2 tokenizers==0.23.1 huggingface-hub==1.18.0 piper-tts==1.4.2 ^
    -d ..\dependency_programe\wheels

:: 2. the custom AVX2 llama-cpp-python wheel (needs VS 2022 C++ Build Tools)
scripts\build_llamacpp_wheel.bat

:: 3. voice models (downloaded into models\)
.venv\Scripts\python.exe -c "from piper.download_voices import download_voice; from pathlib import Path; download_voice('en_US-lessac-medium', Path('../models/piper'))"
.venv\Scripts\python.exe -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-medium.en', local_dir='../models/whisper/medium.en')"
```
