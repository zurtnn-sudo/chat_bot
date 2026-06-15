# Safety Policy

This document is the single, auditable description of how the tutor enforces safety. Safety is **code-enforced** (not just prompt instructions) and **mode-aware** — different modes enforce different rules, summarized in the matrix below.

## Threat model (read this first)
The product is built for a **trusted, internet-isolated LAN** (e.g. a classroom): learners are students, not adversaries, and the network has no internet route. The safety system is designed to **keep ordinary use on-task and age-appropriate**, and to **block obvious unsafe requests** (adult, hateful, hacking/malware). It is **not** hardened against a determined adversary:

- The restricted filter is a **curated keyword/phrase list**. It can be bypassed by paraphrase, obfuscation, or another language.
- The **borderline LLM classifier** adds a semantic check on *ambiguous* input, but it is **off for Technical English** (the "English-practice" framing doesn't fit) and is a best-effort signal, not a guarantee.
- Tokens travel over **plain HTTP** on the LAN (no TLS yet). Treat the network as trusted.

If you deploy outside a trusted LAN, add TLS, expand the keyword lists, and consider a stronger content classifier.

## The three layers (every mode)
1. **Pre-filter (input, before any model call).** `safety/pipeline.classify_pre_model`: English-language check (optional per mode) → restricted keyword/category check (`safety/prefilter.check_restricted`) → educational-relevance. A blocked input returns a template **with no model call** and is logged to `blocked_requests`.
1b. **Borderline classifier (input, optional).** For ambiguous-but-allowed input, a tiny constrained LLM call judges allow / redirect (skipped for modes with `borderline_classifier=False`).
2. **Prompt (model).** The shared preamble: English-only, stay on task, refuse political/adult/offensive/unsafe (hacking/malware/exploits), never invent a persona, never translate.
3. **Post-filter (output, before display).** `safety/postfilter.validate_structured`: required fields present → English-only on the configured fields → restricted-content scan (mode categories) on the whole output. Streaming also runs an **in-stream restricted scan** so nothing unsafe reaches the screen mid-generation. Failures replace the output with a safe fallback.

Also: **meta/identity questions** ("who are you?", "help") return a canned line with no model call; **blocked input never reaches the model.**

## Restricted keyword categories (`content/safety/restricted_keywords.json`)
`online` (browsing/social/web) · `politics` · `adult` · `media_titles` (movies/songs/images) · `offensive` · `code_unsafe` (hacking, malware, exploits, credential theft).

## Per-mode policy matrix
| Mode | Enforced categories | Input English check | Borderline classifier | English-only output check |
|------|---------------------|:---:|:---:|---|
| Grammar | all | ✅ | ✅ | all fields |
| Free Practice | all | ✅ | ✅ | all fields |
| Vocabulary | all | ✅ | ✅ | all fields |
| Technical English | politics, adult, offensive, **code_unsafe** (drops `online` + `media_titles`) | ❌ | ❌ | all fields |
| Mistake Review | all | ✅ | ✅ | all fields |

**Why Technical English differs:** it teaches the *English of technology*, so legitimate tech/web vocabulary (`http`, `website`, `download`, `API`) must be allowed — hence `online`/`media_titles` are dropped, while `code_unsafe` is **added** to block hacking/malware. Its input may contain code/jargon that trips language detection, so the input English check and the English-practice borderline classifier are off; **the model's output is still fully English-checked** (every field), and the prompt forbids unsafe content and code-execution help.

## What is guaranteed vs. best-effort
- **Guaranteed:** blocked input makes no model call; output is structured and English-checked; the deterministic keyword block is applied per the matrix.
- **Best-effort:** catching paraphrased/obfuscated unsafe intent; the LLM classifier's judgment; coverage of the curated keyword lists.

## Where to change policy
- Per-mode rules: `backend/app/modes/registry.py` (`restricted_categories`, `borderline_classifier`, `english_check_fields`, `check_input_language`).
- Keyword lists / templates: `content/safety/*.json`.
- Enforcement code: `backend/app/safety/` + `backend/app/core/tutor_engine.py`.
- Regression tests: `backend/tests/eval/` (safety + per-mode suites).
