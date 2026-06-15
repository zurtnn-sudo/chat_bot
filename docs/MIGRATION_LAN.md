# Migration Plan — Single-user Desktop → Multi-user LAN Server

> **Goal:** evolve the current 100%-offline single-user desktop tutor into a **multi-user, internet-isolated LAN application**: one GPU **server** runs Python + the model + MySQL; many thin **React/Electron clients** connect over the LAN with per-user accounts.
>
> **Locked decisions:** central server · per-user accounts · **MySQL** (not Mongo/Postgres) · GPU inference, snappy/concurrent · tech-English scoped mode · still air-gapped (no internet at runtime).

## Carries over unchanged (the spine is reused)
- 3-layer safety (pre-filter → in-stream scan → post-filter), the meta/identity responder, and refusal templates.
- The **generic mode framework** (`modes/registry.py`, `modes/structured.py`) and all six modes.
- Streaming over SSE, constrained JSON decoding (GBNF), the prompt manager + content JSON.
- `ModelConnector` abstraction and the **offline eval harness** (safety / grammar / per-mode).
- Because **all SQL is isolated** in `db/database.py` + `db/repositories.py`, the DB swap is contained to those files.

---

## Phase 1 — MySQL data layer (swap the DB, keep single-user)
**Why first:** isolate the riskiest infra change before adding multi-user/auth.

- Add **MySQL/MariaDB** on the server. Add Python deps: **SQLAlchemy 2.0 + `asyncmy`** (async) — or SQLAlchemy Core + `PyMySQL` with a `QueuePool` if staying sync.
- Port `backend/app/db/schema.sql` → MySQL DDL: `INTEGER PRIMARY KEY AUTOINCREMENT` → `BIGINT AUTO_INCREMENT PRIMARY KEY`; `TEXT`→`VARCHAR/TEXT`; `date('now', ...)` → `CURDATE() + INTERVAL n DAY`; `INSERT OR IGNORE` → `INSERT IGNORE`; keep `created_at` as `DATETIME` (UTC).
- Rewrite `database.py` (engine + pool + migrate/seed) and `repositories.py` (same method signatures) against MySQL. Keep the repository interface identical so the engine is untouched.
- Replace SQLite-specific date logic in `_streak_days`/`get_stats`/review scheduling with MySQL equivalents.

**Config:** add `TUTOR_DB_URL` (e.g. `mysql+asyncmy://user:pass@127.0.0.1/tutor`).

**Verify:** `py tests/eval/run_eval.py --modes --runtime llamacpp` stays **safety 13/13 + meta 14/14 + per-mode 49/49** with the MySQL-backed repos; a scripted check that sessions/messages/mistakes/vocab/stats round-trip.

---

## Phase 2 — Per-user accounts + multi-user data model
- New **`users`** table (id, username, password_hash [bcrypt/argon2], display_name, english_level, created_at).
- Add **`user_id`** FK to `sessions`, `mistakes`, `vocabulary_items`, `review_items`, `lesson_progress`; **per-user settings** (move `settings` to per-user, or a `user_settings` table). Drop the single-row `student_profile` assumption.
- **Auth:** `POST /auth/login` → short-lived bearer **token** (JWT or opaque token table). FastAPI dependency injects the current `user_id`; every data route and `/chat*` requires it.
- Engine: thread `user_id` through `_prepare`/`_finalize` and every repo call so data is **scoped per user** (mistakes, vocab, history, streak/XP, settings).

**Verify:** two accounts have fully isolated progress (streak/XP/mistakes/review); unauthenticated requests are rejected (401); a user only ever sees their own rows.

---

## Phase 3 — LAN serving + access control
- Change `config.load_config`: replace the **loopback-only guard** with a configurable bind (`TUTOR_HOST`, default still `127.0.0.1`; set to `0.0.0.0` or the LAN IP for the server). Document that exposing beyond loopback **requires** the Phase-2 token.
- Require the bearer token on all non-auth routes (middleware/dependency). Add basic rate limiting + sane request size limits.
- CORS isn't needed for Electron, but lock allowed origins if a browser client is ever used.

**Verify:** reachable from a second LAN machine *with* a valid token; rejected *without*; confirmed unreachable from outside the LAN (air-gap intact).

---

## Phase 4 — GPU inference + concurrency ("snappy", many users)
- Build **GPU `llama-cpp-python`** on the server (CUDA/Metal/ROCm to match the GPU); set `n_gpu_layers` to offload as many layers as VRAM allows. Add `TUTOR_N_GPU_LAYERS` to config (already present) + a GPU build note.
- **Concurrency:** the single llama context still serializes. Run a **worker pool** — N model instances sized to VRAM/RAM — behind an **async request queue**. Replace the per-connector `asyncio.Lock` with a pool/semaphore that dispatches to a free worker; preserve streaming per request.
- **UX:** clients show "you're in line… / thinking…" with position when all workers are busy.

**Verify:** load test with K simultaneous learners — measure tokens/sec/worker, queue wait, and that streaming stays smooth; confirm no context corruption under concurrency (the existing serialization invariant must hold per worker).

---

## Phase 5 — Thin client (React 19 + Vite in Electron)
- Scaffold **React 19 + Vite**; port the current renderer (top bar, mode tabs, themed bubbles, Progress drawer) into components. Build to `dist/`; Electron loads the built assets (offline).
- **Remove the Python sidecar spawn** (`sidecar.js`); the client now reads a **configurable server URL** and shows a **login screen** (token stored in-app). `api-client` sends the bearer token; SSE streaming unchanged.
- Electron Builder packages a **client-only** installer (no Python/model bundled — those live on the server).

**Verify:** client on a separate PC logs in, runs all modes over the LAN with streaming, and shows that user's own progress; first-run server-URL configuration works.

---

## Phase 6 — Tech-English (scoped) mode
- Add a `ModeSpec` `tech_english` (template + schema + examples) via the existing framework. Focus: **English used in tech/work** — standup updates, code-review comments in English, reading a spec, writing a clear bug report, tech vocabulary — **not** a coding assistant.
- Reconcile with safety: tech English brushes against restricted "online/website/app" keywords. Either (a) keep the mode's scope to safe workplace-tech communication that avoids those, or (b) add a **mode-aware allowlist** so benign tech terms pass while the web/social *topics* stay blocked. Keep English-only output + post-filter.
- Add a `content/vocabulary/tech_*.json` bank and tech-English few-shot examples.

**Verify:** extend the per-mode eval with `tech_english` (structured fields, English-only, on-topic, restricted-input still blocked, no model call when blocked); manual check it teaches English and never becomes a general coding Q&A.

---

## Phase 7 — Server + client packaging (air-gapped)
- **Server:** reproducible install bundle — Python venv (pinned wheels incl. GPU `llama-cpp-python`), MySQL/MariaDB, the GGUF model, content files, a service unit (systemd/NSSM) and a seed/migration step. All installed from local artifacts (no internet).
- **Client:** Electron Builder installer with the configurable server URL.
- **Offline verification:** stand up server + 2 clients on a network with no internet route; run the full learner flow end-to-end.

---

## Key risks & decisions
| Topic | Note |
|---|---|
| **Concurrency vs VRAM** | Each worker holds a full model in VRAM/RAM. Worker count is bounded by hardware; size it, and keep the queue UX honest. |
| **Dropping the loopback guard** | This is the biggest security change. The token + LAN isolation are the mitigations; never bind to a routable interface. |
| **Auth strength** | Hash passwords (argon2/bcrypt), expire tokens, store secrets in server config — not in the client bundle. |
| **MySQL in an air-gapped install** | One-time server install (MariaDB is a drop-in). Clients need nothing. |
| **Tech-English vs safety** | Easy to accidentally reopen restricted web/social topics; keep the mode's scope tight and eval it. |
| **Relationship to ARCHITECTURE.md** | That doc describes the single-user desktop design; this plan is the deliberate evolution to client/server LAN. |

## Suggested order & checkpoints
Phase 1 → 2 → 3 are the backbone (DB, identity, LAN). Phase 4 (GPU/concurrency) and Phase 5 (thin client) can proceed in parallel once 1–3 land. Phase 6 (tech-English) is independent and low-risk. Phase 7 packages it. **Re-run the eval after every phase** as the regression gate.
