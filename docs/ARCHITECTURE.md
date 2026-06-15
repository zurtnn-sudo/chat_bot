# Offline English Learning Desktop Tutor — Technical Plan

> ⚠️ **This is the ORIGINAL design plan, kept for history.** It does not reflect
> later changes (the project is now built: React 19 + Vite client, 4 modes incl. a
> Code mode, voice in/out, multi-user LAN). For the **current** state see
> **[DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md)** and **[architecture_map.png](architecture_map.png)**.

> **Status:** Design only. No application code yet.
> **Target:** 100% offline desktop app. Electron UI + Python 3.10 sidecar + local LLM (Ollama in dev, llama.cpp in prod).
> **Hardware baseline:** mid-range, CPU-only (16 GB RAM, no usable GPU). Sweet spot = a 7–8B instruct model at Q5_K_M.
> **Quality posture:** quality > size > speed. Correction accuracy, natural conversation, safety (zero leaks), and output reliability are all first-class — see §11 for the quality strategy that backs each one.
> **Principle:** This is a *structured English tutor*, not a general chatbot. Safety and topic restriction are enforced in code, not only in the prompt.

---

## 1. Complete Technical Architecture

### 1.1 High-level shape

```
┌──────────────────────────────────────────────────────────────┐
│ Electron App (desktop window)                                  │
│                                                                │
│  ┌───────────────┐   IPC    ┌──────────────────────────────┐  │
│  │ Renderer (UI) │ <──────> │ Main process (Node)          │  │
│  │  HTML/CSS/JS  │ contextBridge │  - spawns Python sidecar │  │
│  └───────────────┘          │  - health checks             │  │
│         │ HTTP (127.0.0.1)   │  - lifecycle / shutdown      │  │
│         ▼                    └──────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────────────┐ │
│  │ Python 3.10 Sidecar  —  FastAPI on 127.0.0.1:<port>       │ │
│  │                                                          │ │
│  │  Safety Pipeline → Tutor Engine → Model Connector        │ │
│  │  SQLite (data) + Content Library (JSON/MD)               │ │
│  └──────────────────────────────────────────────────────────┘ │
│         │ local only                                           │
│         ▼                                                      │
│  ┌──────────────────┐     ┌──────────────────────────────────┐│
│  │ Ollama (dev)     │ or  │ llama.cpp + GGUF (prod, bundled)  ││
│  │ 127.0.0.1:11434  │     │ in-process or local subprocess   ││
│  └──────────────────┘     └──────────────────────────────────┘│
└──────────────────────────────────────────────────────────────┘
```

### 1.2 Process model

- **Electron main process** owns the app lifecycle. On launch it:
  1. Picks a free loopback port (or uses a fixed one with fallback).
  2. Spawns the Python sidecar as a child process, passing the port + DB path + content path via CLI args / env.
  3. Polls `GET /health` until ready (with timeout + user-facing "Starting tutor…" splash).
  4. On window close / quit, sends `POST /shutdown` then SIGTERM, with a hard-kill fallback.
- **Python sidecar** is the brain. It is the *only* component that talks to the LLM and the DB. The UI never reaches the model directly.
- **LLM runtime** is abstracted behind `ModelConnector` so dev (Ollama) and prod (llama.cpp) are interchangeable.

### 1.3 Why this shape

- Keeps **all logic and safety in Python** (one place to audit), UI stays thin.
- FastAPI on `127.0.0.1` only → no network exposure, easy local dev, clean request/response contract, simple to test with `curl`/pytest without Electron.
- Sidecar pattern is the standard, well-trodden path for Electron + native/Python backends and packages cleanly with Electron Builder `extraResources`.

### 1.4 Request flow (the safety flow, concrete)

```
POST /chat {mode, text, session_id}
   │
   ▼
[1] Language check (is it English?)           ──fail──► safe refusal (ask for English)
   ▼
[2] Restricted-topic / keyword pre-filter     ──block─► predefined redirect (NOT sent to LLM)
   ▼
[3] Educational-relevance check               ──fail──► redirect to safe topic
   ▼
[4] Mode selection + prompt assembly
   ▼
[5] Local LLM generate()
   ▼
[6] Post-filter on model output               ──fail──► safe fallback response
   ▼
[7] Persist (message, mistakes, review items) to SQLite
   ▼
[8] Return structured JSON → UI renders
```

If blocked at [1]–[3], the full user text is **never** sent to the model; a deterministic template is returned and the event is logged in `blocked_requests`.

---

## 2. Folder Structure

```
chat_bot/
├── docs/
│   └── ARCHITECTURE.md            # this file
│
├── electron/                      # Desktop UI (Electron)
│   ├── package.json
│   ├── electron-builder.yml
│   ├── src/
│   │   ├── main/                  # Main process (Node)
│   │   │   ├── main.js            # app lifecycle, window
│   │   │   ├── sidecar.js         # spawn/health/shutdown Python
│   │   │   ├── preload.js         # contextBridge — safe API to renderer
│   │   │   └── config.js          # port, paths, env
│   │   └── renderer/              # UI (no Node access)
│   │       ├── index.html
│   │       ├── styles/
│   │       ├── views/             # one per learning mode
│   │       │   ├── free-practice.js
│   │       │   ├── grammar.js
│   │       │   ├── interview.js
│   │       │   ├── vocabulary.js
│   │       │   ├── daily.js
│   │       │   └── review.js
│   │       ├── components/        # chat bubble, level selector, etc.
│   │       └── api-client.js      # fetch() wrapper to 127.0.0.1
│   └── assets/                    # icons, splash
│
├── backend/                       # Python 3.10 sidecar
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py                # FastAPI app, lifespan, CLI args
│   │   ├── config.py              # settings, paths, runtime selection
│   │   ├── api/
│   │   │   ├── routes_chat.py     # /chat, /modes
│   │   │   ├── routes_review.py   # /review/*
│   │   │   ├── routes_settings.py # /settings
│   │   │   └── routes_health.py   # /health, /shutdown, /runtime
│   │   ├── core/
│   │   │   ├── tutor_engine.py    # orchestrates the safety flow
│   │   │   ├── conversation.py    # session/turn state
│   │   │   └── schemas.py         # pydantic request/response models
│   │   ├── safety/
│   │   │   ├── language_check.py  # English-only validator
│   │   │   ├── prefilter.py       # restricted topics/keywords
│   │   │   ├── relevance.py       # educational relevance
│   │   │   ├── postfilter.py      # output validation
│   │   │   └── loader.py          # loads content/safety/*.json
│   │   ├── prompts/
│   │   │   └── prompt_manager.py  # loads + fills prompt templates
│   │   ├── modes/
│   │   │   ├── base.py            # Mode interface
│   │   │   ├── free_practice.py
│   │   │   ├── grammar.py
│   │   │   ├── interview.py
│   │   │   ├── vocabulary.py
│   │   │   ├── daily.py
│   │   │   └── mistake_review.py
│   │   ├── learning/
│   │   │   ├── mistake_tracker.py
│   │   │   ├── review_scheduler.py  # spaced repetition
│   │   │   ├── lesson_manager.py
│   │   │   └── vocabulary_manager.py
│   │   ├── model/
│   │   │   ├── connector.py        # ModelConnector ABC
│   │   │   ├── ollama_connector.py
│   │   │   └── llamacpp_connector.py
│   │   ├── db/
│   │   │   ├── database.py          # connection, migrations
│   │   │   ├── schema.sql
│   │   │   └── repositories/        # one module per table group
│   │   └── settings/
│   │       └── settings_manager.py
│   └── tests/                      # pytest — safety, modes, db
│       └── eval/                   # offline quality gate: golden sets + runner (§11.5)
│
├── content/                       # Local content library (data, not code)
│   ├── grammar/
│   │   ├── articles.json
│   │   ├── tenses.json
│   │   ├── prepositions.json
│   │   └── sentence_structure.json
│   ├── vocabulary/
│   │   ├── a1_words.json
│   │   ├── a2_words.json
│   │   ├── b1_words.json
│   │   └── b2_words.json
│   ├── practice/
│   │   ├── daily_questions.json
│   │   ├── interview_questions.json
│   │   └── polite_answers.json
│   ├── prompts/
│   │   ├── free_practice.txt
│   │   ├── grammar_correction.txt
│   │   ├── interview_practice.txt
│   │   ├── vocabulary_practice.txt
│   │   ├── mistake_review.txt
│   │   ├── restricted_redirect.txt
│   │   ├── schemas/             # JSON schema per structured mode (constrained decoding)
│   │   └── examples/            # CEFR-tagged few-shot banks: grammar.json, free.json, ...
│   └── safety/
│       ├── restricted_topics.json
│       ├── restricted_keywords.json
│       ├── safe_topics.json
│       └── refusal_templates.json
│
├── models/                        # GGUF model files (prod, bundled at package time)
│   └── .gitkeep                   # large binaries NOT in git
│
└── scripts/                       # build / package helpers
    ├── build_sidecar.py           # PyInstaller/Nuitka entry
    └── fetch_model.py             # dev-time model download (manual, not at runtime)
```

User data (SQLite DB) lives in the OS user-data dir at runtime (e.g. `%APPDATA%/EnglishTutor/tutor.db`), **not** inside the install folder — so it survives updates and is writable.

---

## 3. Module-by-Module Implementation Plan

### Electron layer
- **main.js** — single window, no remote module, `contextIsolation: true`, `nodeIntegration: false`. Loads renderer, manages quit.
- **sidecar.js** — resolves Python executable path (dev: venv python; prod: bundled binary), spawns with port/db/content args, streams stderr to a log file, exposes `ready` promise, handles crash + restart-once policy.
- **preload.js** — exposes a minimal `window.tutor` API (e.g. `chat`, `getSettings`, `setSettings`, `getReviewQueue`) over IPC; renderer has zero Node access.
- **api-client.js** — thin `fetch` wrapper to `http://127.0.0.1:<port>`; injected port comes from main via preload.
- **views/** — one screen per mode; all share a chat component and a level/strictness header.

### Python core
- **main.py** — FastAPI app with `lifespan` that: loads config, opens DB (runs migrations), loads content + safety files into memory, instantiates the configured `ModelConnector`, warms up the model. Binds **only** to `127.0.0.1`.
- **tutor_engine.py** — the orchestrator implementing the §1.4 flow. Pure, testable: takes input + mode + settings, returns a structured result + side-effect intents (what to persist). Calls safety modules in order, short-circuits on block.
- **safety/** — see §5. Each is a pure function over loaded rule sets.
- **prompt_manager.py** — loads `content/prompts/*.txt`, fills placeholders (`{level}`, `{strictness}`, `{user_text}`, `{history}`), enforces a shared system preamble (English-only, educational-only, polite).
- **modes/** — each mode subclasses `base.Mode` and defines: required prompt template, expected output structure, and how to extract mistakes/vocab/review items for persistence.
- **learning/** — `mistake_tracker` writes structured corrections; `review_scheduler` computes `next_review_date` + `mastery_score` (SM-2-lite, see §4 notes); `lesson_manager`/`vocabulary_manager` serve content from the library by level.
- **model/** — `connector.py` defines the ABC; two implementations. Engine depends only on the ABC. **The `generate(prompt, options)` contract accepts a `response_format` option** that carries either a JSON schema (Ollama: `format=<schema>`) or a GBNF grammar (llama.cpp: `grammar=`). This is the seam that makes output *structurally guaranteed* rather than prompt-hoped — both connectors translate the same logical schema into their native constrained-decoding mechanism. `options` also covers `max_tokens`, `temperature`, `stop`, and `stream`.
- **db/** — `database.py` manages a single connection (WAL mode), idempotent migrations from `schema.sql`; repositories wrap SQL so the rest of the code never writes raw SQL.
- **settings_manager.py** — reads/writes the `settings` table; provides typed accessors with defaults.

---

## 4. SQLite Database Schema

WAL mode on; foreign keys on. Timestamps stored as ISO-8601 UTC text. Single-user app (no auth), so `student_profile` has one row.

```sql
-- One row; the local learner.
CREATE TABLE student_profile (
  id              INTEGER PRIMARY KEY CHECK (id = 1),
  display_name    TEXT,
  english_level   TEXT NOT NULL DEFAULT 'A2'   -- A1|A2|B1|B2
                  CHECK (english_level IN ('A1','A2','B1','B2')),
  created_at      TEXT NOT NULL,
  updated_at      TEXT NOT NULL
);

CREATE TABLE sessions (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  mode            TEXT NOT NULL,                -- free|grammar|interview|vocab|daily|review
  started_at      TEXT NOT NULL,
  ended_at        TEXT,
  message_count   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE messages (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id      INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  role            TEXT NOT NULL,                -- user|tutor|system
  content         TEXT NOT NULL,
  was_blocked     INTEGER NOT NULL DEFAULT 0,   -- 0/1
  created_at      TEXT NOT NULL
);
CREATE INDEX idx_messages_session ON messages(session_id);

CREATE TABLE mistakes (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id         INTEGER REFERENCES sessions(id) ON DELETE SET NULL,
  original_sentence  TEXT NOT NULL,
  corrected_sentence TEXT NOT NULL,
  natural_sentence   TEXT,
  mistake_type       TEXT,                      -- controlled enum (see §6): tense|article|preposition|
                                                 -- word_order|word_choice|spelling|punctuation|other
  explanation        TEXT,
  student_level      TEXT NOT NULL,
  created_at         TEXT NOT NULL,
  review_count       INTEGER NOT NULL DEFAULT 0,
  next_review_date   TEXT,                      -- ISO date; NULL = not scheduled
  mastery_score      REAL NOT NULL DEFAULT 0.0  -- 0.0..1.0
);
CREATE INDEX idx_mistakes_due ON mistakes(next_review_date);

CREATE TABLE vocabulary_items (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  word            TEXT NOT NULL,
  definition      TEXT,
  example         TEXT,
  level           TEXT NOT NULL,                -- A1..B2
  source          TEXT,                         -- content file or 'session'
  created_at      TEXT NOT NULL,
  review_count    INTEGER NOT NULL DEFAULT 0,
  next_review_date TEXT,
  mastery_score   REAL NOT NULL DEFAULT 0.0,
  UNIQUE(word, level)
);

-- Unified review queue pointer (supports both mistakes and vocab via type+ref).
CREATE TABLE review_items (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  item_type       TEXT NOT NULL,                -- mistake|vocabulary
  ref_id          INTEGER NOT NULL,             -- FK into mistakes/vocabulary_items
  next_review_date TEXT NOT NULL,
  interval_days   INTEGER NOT NULL DEFAULT 1,
  ease            REAL NOT NULL DEFAULT 2.5,    -- SM-2 ease factor
  last_reviewed   TEXT
);
CREATE INDEX idx_review_due ON review_items(next_review_date);

CREATE TABLE lesson_progress (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  lesson_key      TEXT NOT NULL,                -- e.g. grammar/tenses#present-perfect
  status          TEXT NOT NULL DEFAULT 'not_started', -- not_started|in_progress|done
  score           REAL,
  updated_at      TEXT NOT NULL,
  UNIQUE(lesson_key)
);

CREATE TABLE blocked_requests (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  raw_text        TEXT NOT NULL,
  block_reason    TEXT NOT NULL,                -- non_english|restricted_topic|keyword|non_educational|output_filtered
  matched_rule    TEXT,                         -- which keyword/category fired
  created_at      TEXT NOT NULL
);

CREATE TABLE settings (
  key             TEXT PRIMARY KEY,
  value           TEXT NOT NULL                 -- JSON-encoded value
);
-- Seeded keys: english_level, learning_mode, correction_strictness,
-- response_length, save_history, save_mistakes.
```

**Scheduler note:** use a lightweight SM-2 variant. On review grade `q` (0–5): if `q < 3` reset interval to 1 day; else `interval = round(interval * ease)`, `ease = max(1.3, ease + (0.1 - (5-q)*(0.08+(5-q)*0.02)))`. `mastery_score` = clamped function of `review_count` and recent grades. `next_review_date = today + interval_days`.

---

## 5. Safety Filter Design (3 layers, code-enforced)

The LLM prompt is **layer 2 only**. It is never the sole defense.

### Layer 1 — Pre-filter (before the model)
Runs on raw user input, in this order; first failure short-circuits and returns a template:

1. **Language check** (`language_check.py`)
   - **Offline language-ID library**, not a hand-rolled heuristic: bundle `lingua-py` (high accuracy, fully offline, good on short text) — fallback option `fasttext` + `lid.176` if memory/size becomes an issue. Restrict the detector to a small candidate set (English + the few languages your learners actually speak) to raise short-text accuracy.
   - If detected language ≠ English with sufficient confidence → return the "Please write in English" template (`block_reason=non_english`).
   - Tunable threshold; very short inputs ("hi", "ok", numbers, names) are whitelisted as English to avoid false blocks. Library choice is isolated behind `language_check.py` so it can be swapped without touching the engine.
2. **Restricted keyword / topic match** (`prefilter.py`)
   - Case-insensitive, normalized (strip punctuation, collapse spaces, basic leetspeak normalization) matching against `restricted_keywords.json` and category patterns in `restricted_topics.json`.
   - Categories: online/web/social-media/search, politics, sexual/adult, movies/books/songs/photos & specific titles, offensive/insulting language, general non-educational.
   - Match → `restricted_redirect.txt` template (`block_reason=restricted_topic|keyword`). Full text **not** forwarded to the model.
3. **Educational-relevance check** (`relevance.py`)
   - Positive-signal check against `safe_topics.json` (grammar, vocabulary, interview, daily routine, polite email, etc.) plus mode context. If clearly off-domain and not caught above → redirect (`block_reason=non_educational`).
   - Tuned to be permissive (avoid false blocks on legitimate learner sentences).

**1b. Borderline LLM classifier (zero-leak insurance, conditional).**
A full LLM safety pass on every turn is too slow on CPU, so it runs *only* when the rule-based filters are uncertain — i.e. no clear allow/block signal (the "gray zone"). It uses a **constrained classification call**: tiny grammar that forces output to one token from `{allow, redirect_restricted, redirect_non_educational}`, `max_tokens` ~2, low temperature. This catches paraphrased/obfuscated restricted intent that keyword lists miss, at the cost of one fast call only on ambiguous inputs. Result is logged with `matched_rule='llm_classifier'`. Clear-cut inputs skip it entirely, so typical latency is unaffected.

### Layer 2 — Prompt control
- Shared system preamble injected into every prompt: English-only output, educational-only scope, polite/encouraging tone, refuse + redirect on restricted topics using the exact template wording, never translate.
- Mode-specific templates constrain output **structure** (see §6).

### Layer 3 — Post-filter (before showing to user)
`postfilter.py` validates model output:
- **English-only output** — same language heuristic on the response; if the model replied in another language or translated, replace with safe fallback.
- **Restricted content leak check** — re-run keyword/category match on the *output*.
- **Structure check** — for structured modes (grammar/interview), verify required sections exist; if malformed, one bounded retry, then graceful fallback.
- **Tone/safety** — offensive-language scan.
- Any failure → safe fallback response + log to `blocked_requests` (`block_reason=output_filtered`).

### Safety data files (examples of shape)

`refusal_templates.json`
```json
{
  "non_english": "Please try writing your question in English. I will help you correct it.",
  "restricted_topic": "I’m here to help you practice English for educational purposes. Let’s choose a safe learning topic. Please write one sentence about your daily routine.",
  "non_educational": "Let’s keep our focus on English practice. Please write one sentence about your day, and I’ll help you improve it.",
  "output_filtered": "Let’s try that again with a simple English practice sentence. Could you describe your morning routine?"
}
```
`restricted_keywords.json` → `{ "categories": { "online": ["website","browser","social media", ...], "politics": [...], "adult": [...], "media_titles": [...], "offensive": [...] } }`

All files are loaded once at startup and hot-reloadable in dev.

---

## 6. Prompt Template Plan

Every template = **shared preamble** + **mode block** + **filled variables**. Stored as `.txt` with `{placeholders}`.

**Shared preamble (prepended to all):**
> You are a kind, patient, offline English tutor. Reply **only in English**. Help only with English learning (grammar, vocabulary, interview, daily conversation, polite writing). Never discuss online/social/political/adult/media topics; if asked, politely redirect to a safe English practice task. Never translate. Be encouraging and never insulting. The learner's CEFR level is **{level}**; correction strictness is **{strictness}**; keep responses **{response_length}**.

**Per-mode output contracts:**

- `grammar_correction.txt` → must output exactly:
  ```
  Corrected sentence: ...
  More natural sentence: ...
  Explanation: ...
  Practice: ...
  ```
- `free_practice.txt` →
  ```
  Correction: ...
  Answer: ...
  Next question: ...
  ```
- `interview_practice.txt` → ask one role-appropriate interview question, give brief feedback on the learner's previous answer, model a strong sample answer at their level.
- `vocabulary_practice.txt` → present N words at `{level}` with definition + simple example + one fill-in practice; pull candidate words from the content library.
- `mistake_review.txt` → given a stored mistake (`{original}`, `{corrected}`, `{explanation}`), re-explain simply and generate one fresh practice item.
- `restricted_redirect.txt` → the deterministic redirect (mirrors the refusal template; used when we still route through the model for a soft redirect, though hard blocks bypass the model).

**Structured output via constrained decoding (output reliability).**
The output "contracts" above are not just prompt instructions — each mode defines a **JSON schema** that the model is forced to emit through constrained decoding (`response_format` on the connector, §3). The UI then renders that JSON into the human-readable section format. This guarantees the 4-section grammar layout, the free-practice triplet, etc. come out parseable *every time*, and lets the post-filter validate fields instead of regex-scraping prose. Example grammar schema:
```json
{ "corrected_sentence": "string", "more_natural_sentence": "string",
  "explanation": "string", "practice_sentence": "string",
  "mistake_type": "tense|article|preposition|word_order|word_choice|spelling|punctuation|other" }
```
`mistake_type` is a constrained enum (the controlled taxonomy in §4) so classification is consistent and reviewable.

**Few-shot example banks (correction accuracy + naturalness).**
Each mode template carries a small set of curated, **CEFR-level-tagged few-shot examples** stored in the content library (e.g. `content/prompts/examples/grammar.json` keyed by level). The prompt manager injects 2–4 examples matching the learner's `{level}`. This is the single biggest lever for correction accuracy and natural, level-appropriate tone on a 7–8B model — far more reliable than instructions alone. Examples are data, not code, so they can be improved without touching the engine.

**Variable sources:** `{level}`, `{strictness}`, `{response_length}` from settings; `{history}` from conversation manager (trimmed to a token budget); `{user_text}` from request; content variables and few-shot examples from the library managers.

---

## 7. Development Roadmap (sequenced, with exit criteria)

| Phase | Deliverable | Done when |
|------|-------------|-----------|
| 1 | Electron shell + basic UI | Window opens, mode tabs render, chat box posts to a stub |
| 2 | Python sidecar + FastAPI on 127.0.0.1 | `/health` returns ok; Electron spawns + detects it |
| 3 | SQLite schema + content folders | Migrations run; content files load at startup |
| 4 | Ollama dev connector | `/chat` returns a real local model reply (no safety yet) |
| 5 | Tutor engine + prompt manager | Prompts assembled per mode; structured replies |
| 6 | English-only + restricted pre-filter | Non-English / restricted input returns templates, logged |
| 7 | All 6 modes implemented | Each mode returns its contracted format |
| 8 | Mistake tracking + review scheduler | Mistakes persist; due items computed by date |
| 9 | Post-filter + redirect system | Bad output replaced; full 3-layer flow verified |
| 10 | llama.cpp prod connector + GGUF | Same engine works with `RUNTIME=llamacpp` |
| 11 | Package (Electron Builder + sidecar + model) | Installer produces a runnable app on a clean machine |
| 12 | Offline verification | Full feature pass with network disabled |

---

## 8. Packaging Strategy (full offline)

- **Python sidecar** → freeze with **PyInstaller** (recommended first; Nuitka later if startup/size needs it) into a single-folder or one-file binary. Include FastAPI/uvicorn. Output goes to Electron's `extraResources`.
- **llama.cpp** → bundle the prebuilt `llama-server`/library binary for the target OS (Windows first) in `extraResources`. Backend launches it on a loopback port or links the library.
- **GGUF model** → bundle one quality-tier instruct model under `resources/models/`, **Q5_K_M** (quality > size on this hardware; Q5_K_M is a clear step up from Q4 with acceptable CPU speed at 7–8B). **Recommended default: Qwen2.5-7B-Instruct (Q5_K_M, ~5.4 GB)** — strong instruction-following, structured-output adherence, and English explanation quality, which is exactly what the constrained-decoding + tutoring design leans on. **Alternatives to evaluate:** Llama-3.1-8B-Instruct (Q5_K_M, ~5.7 GB) for conversational naturalness, Mistral-7B-Instruct as a lighter fallback. Final pick is decided by the §11 eval harness, not vibes. **Never download at runtime.**
  - *RAM budget on a 16 GB machine:* a 7–8B Q5_K_M model needs ~6–7 GB resident; comfortable alongside Electron + Python. Keep the model resident (no per-turn reload) and cap context to fit.
- **Content + safety files** → copied as-is into `extraResources` (read-only).
- **Electron Builder config** (`electron-builder.yml`): `extraResources` for `{sidecar binary, llama.cpp binary, models, content}`; NSIS target for Windows; per-OS artifacts later.
- **Paths at runtime:** read-only resources resolved relative to `process.resourcesPath`; the **writable SQLite DB** created in the per-user app-data directory on first launch (seed from `schema.sql`).
- **Offline guarantee:** no network calls in any runtime path; the only outbound socket is the local llama.cpp/Ollama loopback. A CI/test step runs the app with networking disabled (Phase 12).

---

## 9. Risks and Key Technical Decisions

| Risk / Decision | Notes & mitigation |
|---|---|
| **Install size (5–12 GB)** | Driven by the GGUF model. Pick the smallest model that meets quality; offer a "download better model" optional flow later (still local, user-initiated). Ship one default. |
| **Cold-start latency** | Loading a multi-GB model takes seconds. Mitigate: warm the model in FastAPI `lifespan`, show splash, keep model resident (`unload_model` only on explicit low-memory setting). |
| **CPU generation speed (quality model, no GPU)** | A 7–8B Q5_K_M on CPU is a few tokens/sec — quality but not instant. Mitigate: **stream tokens to the UI** so it feels responsive; keep `response_length` default "short/normal"; tune llama.cpp threads to physical cores; cap context with a history-trim budget; the borderline LLM classifier (§5) runs only on ambiguous inputs and emits ~2 tokens, so it's cheap. Set user expectations with a typing indicator. |
| **Quality model vs. install size** | We accept the larger end of the 5–12 GB range deliberately (quality > size). Single bundled model keeps it predictable; no runtime downloads. |
| **Sidecar lifecycle / orphan processes** | Track PID, graceful `/shutdown` then SIGTERM then hard kill; restart-once on crash; log stderr to file for support. |
| **English-only detection accuracy** | Pure-offline heuristic will have edge cases. Tune thresholds, whitelist short inputs, prefer false-negatives (let through) at Layer 1 since Layers 2–3 also guard; log to refine rules. |
| **Safety false positives** | Over-blocking frustrates learners. Keep keyword lists curated, normalize carefully, make `safe_topics` permissive, review `blocked_requests` to tune. |
| **Model ignores English-only / structure** | Post-filter enforces; bounded retry; deterministic fallback templates. Don't trust the prompt alone. |
| **PyInstaller + uvicorn/FastAPI quirks** | Hidden imports, multiprocessing on Windows. Mitigate: pin deps, test frozen build early (don't defer to Phase 11), prefer single-process uvicorn. |
| **Port conflicts** | Pick a free ephemeral port in main, pass to sidecar; never hardcode-only. |
| **DB location vs. updates** | Keep DB in user-data dir, never in install dir, so app updates don't wipe progress. |
| **Dev/prod runtime parity** | The `ModelConnector` ABC is the seam; integration-test both connectors against the same engine tests. |
| **Cross-platform later** | Build Windows-first; keep OS-specific bits (binary names, paths) isolated in config so macOS/Linux is additive. |

**Locked decisions:** Electron (not Tauri) for UI + packaging via Electron Builder; FastAPI loopback (Option A) over stdio for v1; SQLite single connection in WAL; safety enforced in code across 3 layers; **one bundled 7–8B Q5_K_M GGUF model (default: Qwen2.5-7B-Instruct), no runtime downloads**; **structured output via constrained decoding** (JSON schema / GBNF); **offline language-ID via `lingua-py`**; **few-shot example banks** per mode; **an offline eval harness gates quality** (§11).

---

## 10. Recommended First MVP Milestone

**Goal: a vertical slice that proves the architecture end-to-end, offline, with safety — using Ollama (dev runtime).**

Scope (Phases 1–6 + one mode from 7):
1. Electron window with a single **Grammar Correction** screen (chat input + formatted output).
2. Python sidecar on `127.0.0.1`, spawned and health-checked by Electron.
3. SQLite created with the full schema; settings seeded (default level A2).
4. Ollama connector returning real local replies, **with constrained JSON output** for the grammar schema (proves the `response_format` seam works before the llama.cpp swap).
5. Tutor engine + prompt manager producing the grammar-correction 4-section format from the validated JSON, **with level-tagged few-shot examples** injected.
6. **Full 3-layer safety on this one path**: `lingua` language check, restricted pre-filter (+ borderline LLM classifier), post-filter — with template redirects and `blocked_requests` logging.
7. Persist each turn to `messages`, and each correction to `mistakes` (with constrained-enum `mistake_type`).
8. **A small offline eval harness** (golden sets for safety + grammar correction) that runs in CI and gates regressions — established now so quality is measurable from day one.

**MVP acceptance criteria:**
- App launches with no internet; sidecar starts; UI talks only to `127.0.0.1`.
- A non-English sentence returns the English-only template (not a model reply).
- A restricted-topic input returns the redirect template and is logged.
- A normal sentence returns the 4-section grammar correction and is saved to `mistakes`.
- Killing the window cleanly stops the sidecar (no orphan Python).

This slice exercises every architectural seam (IPC, loopback API, safety pipeline, model connector, DB, content loading) **plus the quality machinery** (constrained decoding, few-shot, language-ID, eval harness). Everything after MVP is breadth (more modes, review scheduler, llama.cpp swap, packaging) on a proven, *measured* spine.

---

## 11. Quality Strategy (quality-first refinements)

Decided context: **mid-range CPU-only hardware**, **quality prioritized across correction accuracy, natural conversation, zero-leak safety, and output reliability**. The mechanisms below are how each of those is actually delivered rather than hoped for.

### 11.1 Model selection — earned, not assumed
- Default **Qwen2.5-7B-Instruct, Q5_K_M** (~5.4 GB). Strong instruction-following and structured-output adherence — the traits this design depends on.
- Evaluate against **Llama-3.1-8B-Instruct (Q5_K_M)** and **Mistral-7B-Instruct** using the eval harness (§11.5). The winner ships; the loser stays as a documented alternative.
- Q5_K_M over Q4 because quality > size here; both stay within the 16 GB RAM budget.

### 11.2 Output reliability — constrained decoding
- Every structured mode emits a **JSON schema-constrained** response (Ollama `format`, llama.cpp GBNF grammar), translated by the `ModelConnector` from one logical schema.
- The post-filter validates **fields**, not prose; malformed output is impossible-by-construction, with one bounded retry as belt-and-braces.
- `mistake_type` and similar are **constrained enums**, giving consistent, reviewable classification for the mistake tracker and review scheduler.

### 11.3 Correction accuracy & naturalness — few-shot, level-calibrated
- **CEFR-tagged few-shot banks** per mode (`content/prompts/examples/*.json`), 2–4 injected by learner level. Biggest quality lever on a 7–8B model.
- Strictness setting (gentle/normal/strict) selects example sets and instruction emphasis, not just a sentence in the prompt.
- Examples are data → improvable without code changes, and themselves covered by eval cases.

### 11.4 Zero-leak safety — defense in depth
- **Layer 1** fast rule-based pre-filter (keywords/categories, normalized) + **`lingua` offline language-ID**.
- **Layer 1b** constrained **LLM classifier on borderline inputs only** — catches obfuscated/paraphrased restricted intent the lists miss, without per-turn latency cost.
- **Layer 2** strict English-only/educational system preamble.
- **Layer 3** post-filter re-runs language-ID + restricted scan on the *output* and validates structure.
- Every block is logged to `blocked_requests` with the firing rule → the lists and thresholds are tuned from real data, not guesses.

### 11.5 Measurement — offline eval harness (the quality gate)
- `backend/tests/eval/` holds **golden datasets**:
  - **Safety set:** non-English inputs, each restricted category (incl. obfuscated phrasings), and legitimate-but-tricky learner sentences (false-positive guards). Metric: block precision/recall; target near-zero leaks **and** low false-block rate.
  - **Correction set:** sentences with known errors + acceptable corrections per CEFR level. Metric: correction validity, mistake-type accuracy, format validity (should be ~100% with constrained decoding).
  - **Conversation set:** prompts checked for English-only, on-topic, polite tone.
- Runs fully offline against the bundled model; used to (a) **choose the model**, (b) **gate regressions** when prompts/examples/filters change, (c) **tune thresholds**. Established at MVP so quality is a number from day one.

### 11.6 Conversation context management
- History trimmed to a token budget that leaves room for few-shot + constrained output within the model's context window.
- Streaming responses to the UI to keep the CPU-bound model feeling responsive.
```
