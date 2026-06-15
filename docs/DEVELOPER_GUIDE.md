# Developer Guide — Offline English & Coding Tutor

Everything a developer needs to run, understand, customize, and re-package this
project. It is designed to run **100% offline** (no internet) on Windows 11.

> New here? Read this top-to-bottom once, then keep it as a reference. The big
> picture is in [architecture_map.png](architecture_map.png) and
> [ARCHITECTURE.md](ARCHITECTURE.md); safety is in [SAFETY.md](SAFETY.md);
> air-gapped install/deploy is in [../DEPLOY_OFFLINE.md](../DEPLOY_OFFLINE.md).

---

## 1. What this project is

A local desktop tutor that helps a learner practise **English** and **coding**,
with **voice in and out** — all offline. Two parts:

- **Backend** — a Python 3.10 FastAPI server (`backend/`) that runs the LLM
  (Qwen2.5-7B GGUF via `llama-cpp-python`), speech-to-text (Whisper via
  `faster-whisper`), text-to-speech (Piper), the safety pipeline, and the
  database (SQLite by default, MySQL optional).
- **Client** — a React 19 + Vite desktop app in Electron (`electron/`) that talks
  to the backend over HTTP and renders the chat, voice controls, and code blocks.

Four learning modes: **Grammar**, **Free Practice** (natural chat), **Vocabulary**,
and **Code** (learn to code in English — ask a concept or paste code).

Design priority: **quality > size > speed**, and **fully offline**.

---

## 2. Repository layout

```
chat_bot/
├─ backend/                      Python FastAPI server
│  ├─ app/
│  │  ├─ main.py                 build_app(): lifespan + all HTTP routes
│  │  ├─ config.py               Config + load_config() (CLI args / env vars)
│  │  ├─ middleware.py           GuardMiddleware: request-size + rate limits
│  │  ├─ security.py             PBKDF2 password hashing + bearer tokens
│  │  ├─ core/
│  │  │  ├─ tutor_engine.py      the per-turn flow (prepare → model → finalize)
│  │  │  ├─ meta.py              "what's your name?" → canned reply (no model call)
│  │  │  └─ schemas.py           Pydantic request/response models
│  │  ├─ modes/
│  │  │  ├─ registry.py          MODES: one ModeSpec per mode (the data that drives everything)
│  │  │  └─ structured.py        streaming-JSON parse + render helpers
│  │  ├─ prompts/prompt_manager.py   loads templates/schemas/examples, builds prompts
│  │  ├─ model/
│  │  │  ├─ factory.py           build_connector / build_stt_connector / build_tts_connector
│  │  │  ├─ connector.py         ModelConnector ABC
│  │  │  ├─ llamacpp_connector.py   in-process GGUF worker pool (default)
│  │  │  ├─ ollama_connector.py  dev-only HTTP alternative
│  │  │  ├─ stt_connector.py     faster-whisper speech-to-text
│  │  │  └─ tts_connector.py     Piper text-to-speech
│  │  ├─ safety/                 3-layer safety (pre-filter → in-stream → post-filter)
│  │  └─ db/                     database.py (tables + migration) + repositories.py
│  ├─ tests/eval/run_eval.py     offline quality gate (no network)
│  └─ requirements.txt           pinned Python deps
├─ electron/                     React 19 + Vite client (in Electron)
│  └─ src/
│     ├─ main/main.js            Electron main process (window, mic permission)
│     └─ renderer/               App.jsx, Login.jsx, Tutor.jsx, CodeBlock.jsx, api.js, theme.js
├─ content/                      ALL editable knowledge (no code) — see §7–§9
│  ├─ prompts/                   *.txt templates, schemas/*.json, examples/*.json
│  ├─ safety/                    restricted_keywords.json, refusal_templates.json, safe_topics.json
│  ├─ vocabulary/                a1_words.json … b2_words.json
│  ├─ practice/                  daily_questions.json
│  └─ grammar/                   articles/tenses/prepositions/sentence_structure.json
├─ models/                       qwen2.5-…gguf, whisper/medium.en/, piper/*.onnx
├─ dependency_programe/          offline installers + Python wheels (see DEPLOY_OFFLINE.md)
├─ scripts/                      build_llamacpp_wheel.bat, fetch_model.py
├─ docs/                         this guide, ARCHITECTURE.md, SAFETY.md, architecture_map.*
├─ setup_offline.bat            one-click offline backend setup
└─ run_server.bat               start the backend (port 8770)
```

---

## 3. Prerequisites

- **Windows 11, 64-bit**, CPU with **AVX2** (Intel 12th-gen or similar). The
  bundled `llama-cpp-python` is an AVX2 build — an AVX512 wheel crashes (`0xc000001d`).
- **Python 3.10** (exactly — not 3.11/3.12/3.13).
- **Node.js** (only to run/build the desktop client).
- Disk: ~11 GB (LLM ~5.4 GB + Whisper ~1.5 GB + wheels/models).

The models live in `models/` and are **never downloaded at runtime**.

---

## 4. First-time setup

### Offline (target machine, no internet)
Use the bundled installers + wheels — see **[../DEPLOY_OFFLINE.md](../DEPLOY_OFFLINE.md)**:
double-click `setup_offline.bat` (installs Python if missing, creates
`backend\.venv`, `pip install --no-index` from `dependency_programe\wheels`).

### Online (developer machine)
```bat
cd backend
py -3.10 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
:: NOTE: llama-cpp-python must be the AVX2 build. If pip pulls a generic wheel that
:: crashes on load, rebuild it: scripts\build_llamacpp_wheel.bat (needs VS 2022 C++ Build Tools).

cd ..\electron
npm install
```

The LLM/voice models must be present in `models/` (already bundled). To (re)fetch
the LLM on a dev machine: `python scripts/fetch_model.py`.

---

## 5. Running the project

### Backend
```bat
run_server.bat            :: serves http://127.0.0.1:8770 (llama.cpp runtime)
```
Equivalent manual command (from `backend/`):
```bat
.venv\Scripts\python.exe -m app.main --runtime llamacpp --port 8770
```
Wait for `Application startup complete` (the first model load takes ~15 s). The
**first account you register becomes the admin**. The DB is created at
`backend\var\tutor.db`.

> Port note: 8765 is the historical default, but on this machine it is taken by
> another app, so `run_server.bat` uses **8770**. Change `set "PORT=…"` in the
> script if needed, and use the same port in the client.

### Client (desktop UI)
```bat
cd electron
npm start
```
On the login screen set **Server URL** to `http://127.0.0.1:8770`, then register /
log in. (You can also call the API directly without Electron.)

### LAN (optional)
Serve other PCs on a trusted, internet-isolated LAN:
```bat
.venv\Scripts\python.exe -m app.main --runtime llamacpp --host 0.0.0.0 --allow-lan --port 8770
```
`--allow-lan` is required on purpose (the server refuses a non-loopback bind
otherwise). See [MIGRATION_LAN.md](MIGRATION_LAN.md).

---

## 6. Configuration reference

All settings come from CLI args / environment (see `backend/app/config.py`). CLI
wins, then env var, then the default.

| Setting | CLI flag | Env var | Default |
|---|---|---|---|
| Bind host | `--host` | `TUTOR_HOST` | `127.0.0.1` |
| Port | `--port` | `TUTOR_PORT` | `8765` |
| Allow LAN bind | `--allow-lan` | `TUTOR_ALLOW_LAN` | off |
| LLM runtime | `--runtime` | `TUTOR_RUNTIME` | `ollama`* |
| LLM file | `--model-path` | `TUTOR_MODEL_PATH` | `models/qwen2.5-…gguf` |
| Context window | `--n-ctx` | `TUTOR_N_CTX` | 4096 |
| Gen / batch threads | `--n-threads` / `--n-threads-batch` | `TUTOR_N_THREADS(_BATCH)` | 0 = auto |
| GPU layers | `--n-gpu-layers` | `TUTOR_N_GPU_LAYERS` | 0 (CPU) |
| Model workers | `--n-workers` | `TUTOR_N_WORKERS` | 1 |
| STT runtime | `--stt-runtime` | `TUTOR_STT_RUNTIME` | `faster-whisper` (`off` to disable) |
| Whisper model dir | `--whisper-model-dir` | `TUTOR_WHISPER_MODEL_DIR` | `models/whisper/medium.en` |
| Whisper device | `--whisper-device` | `TUTOR_WHISPER_DEVICE` | `cpu` (`cuda` for GPU) |
| TTS runtime | `--tts-runtime` | `TUTOR_TTS_RUNTIME` | `piper` (`off` to disable) |
| TTS voice | `--tts-voice-path` | `TUTOR_TTS_VOICE_PATH` | `models/piper/en_US-lessac-medium.onnx` |
| Database URL | `--db-url` | `TUTOR_DB_URL` | SQLite from `db_path` |
| Rate / size limits | — | `TUTOR_RATE_LIMIT_PER_MIN`, `TUTOR_MAX_REQUEST_BYTES`, `TUTOR_MAX_AUDIO_BYTES` | 120/min, 64 KB, 10 MB |

\* `run_server.bat` passes `--runtime llamacpp`; the bare default is `ollama` only
because the eval harness uses it. **Always run the real server with `--runtime llamacpp`.**

---

## 7. How a turn works (request flow)

See the bold-blue path in [architecture_map.png](architecture_map.png). In short
(`backend/app/core/tutor_engine.py`):

1. Client `POST /chat/stream` (SSE) with `{mode, text, session_id}` + bearer token.
2. `_prepare()` loads settings, resolves the session/history, runs the **pre-model
   safety layers** (language → restricted keywords → relevance → optional LLM
   borderline check), catches meta/identity questions, injects grounding content,
   and builds the prompt from the mode's template.
3. If anything is unsafe/off-topic, it short-circuits to a refusal template —
   **no model call** — and logs it.
4. Otherwise the model streams JSON constrained to the mode's schema (GBNF). Each
   chunk is scanned for restricted content and rendered to a partial display.
5. `_finalize()` parses + validates the JSON (Layer 3 post-filter: required fields,
   English-only on the prose fields, no restricted leak), persists it, and emits
   the final `done` event with `display_text`, `speech_text`, and `result`.

Voice is separate: `POST /stt` (audio → text via Whisper) and `POST /tts`
(text → WAV via Piper). Transcribed text is fed through the **same** `/chat` flow,
so voice never bypasses safety.

---

## 8. How to use / extend the modules

### Add a new learning mode (no engine changes)
The engine is generic; a mode is pure data in `backend/app/modes/registry.py`.
To add one:
1. Add a `ModeSpec` to `MODES` with a unique `key`.
2. Create the prompt template `content/prompts/<template>.txt` (use `{preamble}`,
   `{level}`, `{user_text}`, etc. — see existing templates).
3. Create the JSON schema `content/prompts/schemas/<schema_name>.json` (constrains
   the model's output).
4. (Optional) Add few-shot examples `content/prompts/examples/<key>.json`.
5. Add the mode's `key` to the `Mode` literal in `backend/app/core/schemas.py`.
6. Add a tab entry to `MODES` in `electron/src/renderer/Tutor.jsx`.

Key `ModeSpec` fields: `display_fields` (what's shown), `speech_fields` (what TTS
reads), `required` (must be non-empty), `english_check_fields` (which fields the
English-only check applies to — exclude code), `restricted_categories`,
`grounding` (`"vocab"` | `"daily_q"`), `max_tokens`, `needs_history`.

### Swap the model runtime
`backend/app/model/factory.py` maps `config.runtime` to a connector. The default
`llamacpp` runs the GGUF in-process; `ollama` is a dev alternative. To raise
throughput on a GPU box, increase `--n-workers` and set `--n-gpu-layers`.

### Voice
`stt_connector.py` (faster-whisper) and `tts_connector.py` (Piper) load lazily and
report availability via `GET /runtime`. Disable either with `TUTOR_STT_RUNTIME=off`
/ `TUTOR_TTS_RUNTIME=off`.

---

## 9. How to correct / tune the tutor's responses

This is the day-to-day "the tutor said something I want to change" workflow. **Most
tuning needs no Python** — just edit files under `content/` and restart the server.

| You want to… | Edit |
|---|---|
| Change how a mode talks / its instructions | `content/prompts/<template>.txt` (e.g. `grammar_correction.txt`, `free_practice.txt`, `code_lesson.txt`, `vocabulary_practice.txt`) |
| Change the *shape* of a reply (add/remove a field) | the schema in `content/prompts/schemas/` **and** the mode's `display_fields`/`required` in `registry.py` |
| Improve style/consistency with examples | `content/prompts/examples/<key>.json` (few-shot) |
| Change which part is shown vs. spoken | `display_fields` / `speech_fields` in `registry.py` |
| Make replies longer/shorter | `max_tokens` in `registry.py`, or the `{response_length}` wording in the template |
| Change the global tone / English-only / "not a person" rules | `SHARED_PREAMBLE` in `backend/app/prompts/prompt_manager.py` |
| Change a refusal/identity message | `content/safety/refusal_templates.json` |
| Curate vocabulary / practice questions / grammar reference | `content/vocabulary/*.json`, `content/practice/daily_questions.json`, `content/grammar/*.json` |

After editing `content/`, **restart the backend** (templates/rules are cached at
startup). Then re-run the quality gate (§11) to confirm nothing regressed.

---

## 10. How to "retrain" / customize the models

This project does **not** fine-tune a model at runtime — it uses ready-made
offline models and steers them with prompts + constrained decoding (§9). "Retrain"
here means **swap or upgrade a model**, all offline:

- **Tutor LLM** — drop a different GGUF into `models/` and point to it with
  `--model-path` / `TUTOR_MODEL_PATH`. Any instruct GGUF that `llama-cpp-python`
  supports works; keep the AVX2 build of `llama-cpp-python`. Larger/Q-higher =
  better quality, more RAM/slower. If you *do* fine-tune externally, just convert
  the result to GGUF and point at it — no code change.
- **Speech-to-text** — change the Whisper size for the accuracy/speed trade-off:
  put another faster-whisper CTranslate2 model under `models/whisper/<name>` and
  set `--whisper-model-dir`. (`medium.en` ships; `small.en` is faster, `large-v3`
  is more accurate.)
- **Text-to-speech voice** — drop another Piper voice (`.onnx` + `.onnx.json`)
  into `models/piper/` and set `--tts-voice-path`.
- **Safety vocabulary** — extend `content/safety/restricted_keywords.json`
  (categories like `politics`, `adult`, `offensive`, `code_unsafe`). See §12.

To fetch new models on a machine *with* internet (then copy the folder to the
offline target), see the "Rebuilding the bundle" section of
[../DEPLOY_OFFLINE.md](../DEPLOY_OFFLINE.md).

---

## 11. Testing — the offline quality gate

`backend/tests/eval/run_eval.py` runs entirely offline (no network) and gates
behavior. From `backend/`:

```bat
.venv\Scripts\python.exe tests\eval\run_eval.py --modes --runtime llamacpp
```
Flags: `--modes` (per-mode streaming + safety), `--quality` (graded correctness),
plus rule-based safety + meta checks that always run. Golden files live next to it
(`golden_*.json`). Add a case there when you add/change a mode. A non-zero exit
means a check failed (CI-friendly).

---

## 12. Safety system

Three code-enforced layers (`backend/app/safety/`), mode-aware:
1. **Pre-filter** (`prefilter.check_restricted`) — deterministic keyword/category
   match on the input; blocked input never reaches the model.
2. **In-stream scan** — the same check runs over streamed output as it generates.
3. **Post-filter** (`postfilter.validate_structured`) — required fields present,
   English-only on the prose fields (code is exempt in Code mode), no restricted
   leak.

Tune it by editing `content/safety/restricted_keywords.json` (add words to a
category) and `refusal_templates.json` (the messages shown). Per-mode enforcement
is set by `restricted_categories` / `english_check_fields` in `registry.py`. Full
policy + threat model: [SAFETY.md](SAFETY.md).

---

## 13. Database

SQLAlchemy Core, portable between SQLite and MySQL:
- Default: SQLite at `backend/var/tutor.db` (zero setup).
- MySQL/MariaDB: set `TUTOR_DB_URL=mysql+pymysql://user:pass@host:3306/tutor`.

Tables (per-user): `users`, `auth_tokens`, `sessions`, `messages`, `mistakes`,
`vocabulary_items`, `settings`, `blocked_requests`, … defined in
`backend/app/db/database.py`. Schema changes are applied by a lightweight
**additive auto-migration** at startup (adds missing columns; does not
rename/drop). The first registered user is the **admin**.

---

## 14. Offline packaging

The target runs with no internet. `dependency_programe/` holds the Python 3.10 +
Node installers and **all Python wheels** (incl. the AVX2 `llama-cpp-python` and
the voice libraries). `setup_offline.bat` installs from there with
`pip --no-index`. The JS deps live in `electron/node_modules` and are compiled into
`electron/dist` by `npm run build` — so **copy the whole `chat_bot` folder**,
including `models/`, `electron/node_modules/`, and `electron/dist/`. Full
step-by-step + how to regenerate the bundle: **[../DEPLOY_OFFLINE.md](../DEPLOY_OFFLINE.md)**.

---

## 15. Regenerating the architecture map

The diagram source is `docs/architecture_map.dot` (Graphviz). To rebuild the PNG/SVG
(needs Graphviz `dot`):
```bat
"C:\Program Files\Graphviz\bin\dot.exe" -Tpng docs\architecture_map.dot -o docs\architecture_map.png
"C:\Program Files\Graphviz\bin\dot.exe" -Tsvg docs\architecture_map.dot -o docs\architecture_map.svg
```

---

## 16. Troubleshooting (quick)

| Symptom | Fix |
|---|---|
| App crashes on model load (`0xc000001d`) | Wrong `llama-cpp-python` (AVX512 on an AVX2 CPU). Reinstall the bundled AVX2 wheel (see DEPLOY_OFFLINE.md). |
| `Errno 10048` on start | Port in use — change the port in `run_server.bat` and the client URL. |
| "Failed to fetch" in the client | Backend not running, or Server URL/port mismatch. |
| Mic / 🔊 buttons missing | Voice models missing — check `GET /runtime` (`stt`/`tts` → `detail`). |
| 🔊 plays nothing / `NotSupportedError` | The renderer CSP needs `media-src 'self' blob:` (already set in `electron/index.html`); rebuild the client. |

More detail in [../DEPLOY_OFFLINE.md](../DEPLOY_OFFLINE.md).
