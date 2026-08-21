# Offline English & Coding Tutor

A **100% offline** desktop tutor for practising **English** and **coding**, with
**voice in and out**. Nothing is sent to the internet — the language model, speech
recognition, speech synthesis, and database all run locally.

- **Backend** — Python 3.10 FastAPI server: Qwen2.5-7B (GGUF via `llama-cpp-python`),
  Whisper speech-to-text (`faster-whisper`), Piper text-to-speech, a 3-layer safety
  pipeline, and SQLite/MySQL storage.
- **Client** — React 19 + Vite desktop app (Electron): chat, voice controls, and
  syntax-highlighted code blocks.

> **📖 Start here:** [`docs/DEVELOPER_GUIDE.md`](docs/DEVELOPER_GUIDE.md) — how to run,
> understand, customize, retrain, and re-package everything.
> **🗺️ Big picture:** [`docs/architecture_map.png`](docs/architecture_map.png).
> **📦 Offline install/deploy:** [`DEPLOY_OFFLINE.md`](DEPLOY_OFFLINE.md).
> **🛡️ Safety policy:** [`docs/SAFETY.md`](docs/SAFETY.md).

## Learning modes

Four modes run through one generic, spec-driven engine
(`backend/app/modes/registry.py`) with mode-aware safety and streaming. Adding a
mode = a `ModeSpec` + a prompt template + a JSON schema — no engine changes.

| Mode | `mode` | What it does |
|------|--------|--------------|
| **Grammar** | `grammar` | Corrects a sentence; shows the natural version, an explanation, and a practice task. Saves mistakes. |
| **Free Practice** | `free` | A natural, friendly conversation — a single spoken-style reply, like chatting with a person. |
| **Vocabulary** | `vocab` | Teaches 3 words (meaning + example) from the learner's level, plus a practice prompt. |
| **Code** | `tech` | Learn to code *in English*: ask a concept → runnable example + walkthrough; or paste code → explain/fix it. |

Every mode is English-only, kind, and refuses unsafe content; blocked input returns
instantly with **no model call**.

## Voice

- 🎤 **Dictate** — speak instead of type (Whisper → text).
- 🎧 **Hands-free** — speak, the reply is auto-sent and **spoken back** (Piper).
- 🔊 **Play** — read any reply aloud.

Speech-to-text feeds the normal chat flow, so voice never bypasses safety; the code
field is never read aloud.

## Quick start

**Offline target (no internet):** see [`DEPLOY_OFFLINE.md`](DEPLOY_OFFLINE.md) —
double-click `setup_offline.bat`, then `run_server.bat`, then in `electron/` run
`npm start`.

**Developer machine (with internet):**
```bat
:: backend
cd backend
py -3.10 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
cd ..
run_server.bat                 :: serves http://127.0.0.1:8770

:: client (new terminal)
cd electron
npm install
npm start                      :: set Server URL to http://127.0.0.1:8770, then register
```
The **first account you register becomes the admin**. The database is created at
`backend\var\tutor.db` (SQLite, no setup). See the developer guide for the AVX2
`llama-cpp-python` note, MySQL/LAN serving, GPU, and configuration.

## Quality gate (offline)

```bat
cd backend
.venv\Scripts\python.exe tests\eval\run_eval.py --modes --runtime llamacpp
```
Runs the safety, meta, and per-mode suites with no network. See
[`docs/DEVELOPER_GUIDE.md`](docs/DEVELOPER_GUIDE.md) §11.

## Documentation

| Doc | Purpose |
|-----|---------|
| [`docs/DEVELOPER_GUIDE.md`](docs/DEVELOPER_GUIDE.md) | **Main guide** — run, modules, correcting responses, retraining, offline |
| [`docs/architecture_map.png`](docs/architecture_map.png) / `.svg` / `.dot` | Big architecture map (regenerate with Graphviz) |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Original technical design plan |
| [`docs/SAFETY.md`](docs/SAFETY.md) | Per-mode safety policy + threat model |
| [`docs/MIGRATION_LAN.md`](docs/MIGRATION_LAN.md) | Multi-user LAN server design |
| [`DEPLOY_OFFLINE.md`](DEPLOY_OFFLINE.md) | Air-gapped install & deployment |
| [`GPU_README.md`](GPU_README.md) | **GPU acceleration** — annotated GPU code paths + enabling guide |

## Security & offline guarantee

No internet at runtime — no cloud APIs, no telemetry. The only sockets are the local
model runtime and (optionally) a local MySQL. For LAN use, keep the network trusted
and isolated: tokens travel over plain HTTP (TLS is a future option). The server
binds loopback unless you pass `--allow-lan`.
