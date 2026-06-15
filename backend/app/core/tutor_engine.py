"""Tutor engine — orchestrates the safety flow for a chat turn, for ALL modes.

Flow (per ARCHITECTURE.md §1.4), identical for every mode:
  language check -> restricted pre-filter -> relevance -> [borderline classifier]
  -> prompt assembly -> model.generate (constrained) -> post-filter -> persist -> respond.

Blocked inputs never reach the model. Streaming adds an in-stream restricted
scan and still runs the full post-filter before finalizing. The mode-specific
behavior lives entirely in modes/registry.py (data), not here.

Every turn is scoped to a `user_id` (multi-user, Phase 2): all reads/writes go
through per-user repository methods so learners never see each other's data.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from ..config import Config
from ..db.repositories import Repositories
from ..model.connector import GenerateOptions, ModelConnector
from ..modes import structured
from ..modes.registry import MODES, ModeSpec
from ..prompts.prompt_manager import PromptManager
from ..safety import postfilter
from ..safety.loader import SafetyRules
from ..safety.pipeline import classify_pre_model
from ..safety.prefilter import check_restricted
from .meta import is_meta_question
from .schemas import ChatRequest, ChatResponse


@dataclass
class _Prepared:
    """Result of _prepare: either a short-circuit response, or a green light to
    call the model with an assembled prompt."""
    user_id: int
    session_id: int
    mode: str
    kind: str                       # "go" | "blocked" | "info"
    response: Optional[ChatResponse] = None  # set when kind != "go"
    spec: Optional[ModeSpec] = None
    prompt: str = ""
    text: str = ""
    level: str = "A2"
    save_history: bool = True
    save_mistakes: bool = True
    reviewed_ids: List[int] = field(default_factory=list)
    reviewed_vocab_ids: List[int] = field(default_factory=list)


class TutorEngine:
    """Runs the per-turn safety + generation flow for every mode (see module
    docstring). Holds the shared dependencies; mode differences come from MODES."""

    def __init__(self, config, rules, prompts, model, repos):
        """Wire in the collaborators a turn needs: config, safety rules, prompt
        assembler, the model connector, and the per-user data repositories."""
        self.config: Config = config
        self.rules: SafetyRules = rules
        self.prompts: PromptManager = prompts
        self.model: ModelConnector = model
        self.repos: Repositories = repos

    # ---- non-streaming --------------------------------------------------
    async def handle_chat(self, req: ChatRequest, user_id: int) -> ChatResponse:
        """Handle one non-streaming turn: run pre-flight, and if cleared, call the
        model once and finalize; short-circuit responses skip the model entirely."""
        prep = await self._prepare(req, user_id)
        if prep.kind != "go":
            return prep.response
        options = GenerateOptions(max_tokens=prep.spec.max_tokens, temperature=0.3,
                                  response_format=self.prompts.schema(prep.spec.schema_name))
        try:
            raw = await self.model.generate(prep.prompt, options)
        except Exception:
            return self._template_response(prep.user_id, prep.session_id, prep.mode, "model_unavailable", blocked=False)
        return self._finalize(prep, raw)

    # ---- streaming ------------------------------------------------------
    async def handle_chat_stream(self, req: ChatRequest, user_id: int):
        """Handle one streaming turn, yielding SSE-style events (start / queued /
        progress / blocked / replaced / done). Restricted content is scanned in
        the stream and the full post-filter still runs before finalizing."""
        prep = await self._prepare(req, user_id)
        yield {"type": "start", "session_id": prep.session_id, "mode": prep.mode}
        if prep.kind != "go":
            yield self._event(prep.response, "blocked" if prep.response.blocked else "info")
            return

        options = GenerateOptions(max_tokens=prep.spec.max_tokens, temperature=0.3,
                                  response_format=self.prompts.schema(prep.spec.schema_name))

        # If every model worker is busy, tell the client it's queued (it will then
        # wait for a free worker inside generate_stream).
        if self.model.available_slots() <= 0:
            yield {"type": "queued", "session_id": prep.session_id}

        buf = ""
        last_display = ""
        try:
            async for chunk in self.model.generate_stream(prep.prompt, options):
                buf += chunk
                # In-stream safety: never let restricted content reach the screen
                # (mode-aware categories — code keeps web terms, blocks code_unsafe).
                hit = check_restricted(buf, self.rules, prep.spec.restricted_categories)
                if hit:
                    resp = self._blocked(prep.user_id, prep.session_id, prep.mode, prep.text,
                                         "restricted_topic", f"stream:{hit[0]}:{hit[1]}", prep.save_history)
                    yield self._event(resp, "blocked")
                    return
                display = structured.render_partial(buf, prep.spec.display_fields)
                if display and display != last_display:
                    last_display = display
                    yield {"type": "progress", "session_id": prep.session_id, "display_text": display}
        except Exception:
            resp = self._template_response(prep.user_id, prep.session_id, prep.mode, "model_unavailable", blocked=False)
            yield self._event(resp, "info")
            return

        # Generation complete -> Layer 3 full validation + persist.
        resp = self._finalize(prep, buf)
        yield self._event(resp, "replaced" if resp.blocked else "done")

    # ---- shared pre-flight ---------------------------------------------
    async def _prepare(self, req: ChatRequest, user_id: int) -> _Prepared:
        """Run the shared pre-flight common to both flows: load settings, resolve
        session, apply all pre-model safety layers, gather grounding/history, and
        build the prompt. Returns a "go" with a prompt, or a short-circuit response."""
        settings = self.repos.get_settings(user_id)
        level = settings.get("english_level", "A2")
        strictness = settings.get("correction_strictness", "normal")
        length = settings.get("response_length", "normal")
        save_history = settings.get("save_history", True)
        save_mistakes = settings.get("save_mistakes", True)

        spec = MODES.get(req.mode)
        session_id = self.repos.ensure_session(user_id, req.session_id, req.mode if spec else "grammar")
        text = req.text.strip()

        def prep(kind, response=None, **kw):
            # Build a _Prepared with the fields shared by every return path.
            return _Prepared(user_id=user_id, session_id=session_id, mode=req.mode, kind=kind, response=response,
                             spec=spec, text=text, level=level, save_history=save_history,
                             save_mistakes=save_mistakes, **kw)

        if spec is None:
            return prep("info", self._template_response(user_id, session_id, req.mode, "non_educational", blocked=False))

        # History is captured BEFORE this turn's message is added.
        history_str = ""
        if spec.needs_history:
            history_str = self._format_history(self.repos.get_recent_messages(user_id, session_id, 4))

        if save_history:
            self.repos.add_message(user_id, session_id, "user", text)

        # Layer 1: deterministic pre-model classification (mode-aware categories).
        pre = classify_pre_model(text, self.rules, req.mode, spec.restricted_categories,
                                 spec.check_input_language)
        if pre.verdict != "allow":
            return prep("blocked", self._blocked(user_id, session_id, req.mode, text, pre.verdict, pre.matched_rule, save_history))

        # Meta / identity / help question -> instant canned description, no model call.
        if is_meta_question(text):
            return prep("info", self._template_response(user_id, session_id, req.mode, "identity", blocked=False))

        # Mistake review pulls saved mistakes AND vocabulary; short-circuit (no
        # model call) only when the learner has neither yet.
        mistakes_str, words_str = "", ""
        reviewed_ids: List[int] = []
        reviewed_vocab_ids: List[int] = []
        if spec.from_mistakes:
            rows = self.repos.get_recent_mistakes(user_id, 3)
            words = self.repos.get_recent_vocabulary(user_id, 3)
            if not rows and not words:
                return prep("info", self._template_response(user_id, session_id, req.mode, "no_mistakes", blocked=False))
            reviewed_ids = [r["id"] for r in rows]
            reviewed_vocab_ids = [w["id"] for w in words]
            mistakes_str = self._format_mistakes(rows) if rows else "(none yet)"
            words_str = self._format_words(words) if words else "(none yet)"

        if not await self.model.check_model_available():
            return prep("info", self._template_response(user_id, session_id, req.mode, "model_unavailable", blocked=False))

        # Layer 1b: borderline LLM classifier (only when uncertain; skipped for
        # modes like Code Help where the "English practice" framing doesn't fit).
        if self.config.enable_borderline_classifier and spec.borderline_classifier and self._is_borderline(text):
            verdict = await self._classify(text)
            if verdict == "redirect_restricted":
                return prep("blocked", self._blocked(user_id, session_id, req.mode, text, "restricted_topic", "llm_classifier", save_history))
            if verdict == "redirect_non_educational":
                return prep("blocked", self._blocked(user_id, session_id, req.mode, text, "non_educational", "llm_classifier", save_history))

        # Grounding: inject vetted content from the local library (vocab words /
        # safe practice questions) so these modes stay consistent and on-topic.
        suggestions, suggested_question = "", ""
        if spec.grounding == "vocab":
            cands = self.prompts.get_vocab_candidates(level, 6)
            if cands:
                suggestions = "\n".join(f"- {c['word']}: {c['definition']}" for c in cands)
        elif spec.grounding == "daily_q":
            suggested_question = self.prompts.get_practice_question("daily")

        prompt = self.prompts.build(
            spec.template, level, strictness, length, text,
            history=history_str, mistakes=mistakes_str, words=words_str,
            suggestions=suggestions, suggested_question=suggested_question,
            examples_name=spec.key,
        )
        return prep("go", prompt=prompt, reviewed_ids=reviewed_ids, reviewed_vocab_ids=reviewed_vocab_ids)

    # ---- finalize (parse + validate + persist) -------------------------
    def _finalize(self, prep: _Prepared, raw: str) -> ChatResponse:
        """Turn the model's raw output into the final response: parse JSON, run the
        post-filter (Layer 3), and on success render, persist (history/mistakes/
        vocab), and mark reviewed items. Any failure becomes a blocked response."""
        spec = prep.spec
        values = structured.parse_json(raw)
        if values is None:
            return self._blocked(prep.user_id, prep.session_id, prep.mode, prep.text, "output_filtered", "unparseable_json", prep.save_history)

        ok, reason, rule = postfilter.validate_structured(
            values, spec.required, self.rules, spec.restricted_categories, spec.english_check_fields)
        if not ok:
            return self._blocked(prep.user_id, prep.session_id, prep.mode, prep.text, reason or "output_filtered", rule, prep.save_history)

        display = structured.render_final(values, spec.display_fields)
        if prep.save_history:
            self.repos.add_message(prep.user_id, prep.session_id, "tutor", display)
        if prep.save_mistakes and spec.mistake_map:
            self._maybe_save_mistake(prep.user_id, spec, values, prep.text, prep.session_id, prep.level)
        if prep.save_mistakes and spec.saves_vocab:
            self._save_vocabulary(prep.user_id, values, prep.level)
        for mid in prep.reviewed_ids:
            self.repos.mark_mistake_reviewed(prep.user_id, mid)
        for vid in prep.reviewed_vocab_ids:
            self.repos.mark_vocabulary_reviewed(prep.user_id, vid)

        return ChatResponse(session_id=prep.session_id, mode=prep.mode, blocked=False,
                            display_text=display, speech_text=self._build_speech(spec, values),
                            result=values)

    @staticmethod
    def _build_speech(spec: ModeSpec, values: dict) -> str:
        """The spoken-friendly text for TTS: the mode's natural fields (or all
        display fields), joined plainly with no labels."""
        keys = spec.speech_fields or [k for k, _ in spec.display_fields]
        parts = [str(values[k]).strip() for k in keys if values.get(k)]
        return " ".join(parts).strip()

    def _maybe_save_mistake(self, user_id, spec, values, text, session_id, level) -> None:
        """Persist a mistake row per the mode's MistakeMap, but only when there
        really was a correction (flag field truthy and corrected text differs)."""
        mm = spec.mistake_map
        if mm.flag_field and not values.get(mm.flag_field):
            return  # the model signalled there was no real mistake (e.g. had_mistake=false)
        corrected = str(values.get(mm.corrected, "")).strip()
        if not corrected or corrected.lower() == text.strip().lower():
            return  # no correction means no mistake to save
        natural = values.get(mm.natural) if mm.natural else None
        explanation = values.get(mm.explanation) if mm.explanation else None
        mtype = values.get(mm.mistake_type_field) if mm.mistake_type_field else mm.mistake_type_const
        self.repos.add_mistake(user_id, session_id, text, corrected, natural, mtype, explanation, level)

    def _save_vocabulary(self, user_id, values, level) -> None:
        """Persist the (up to three) word/definition/example triples a vocab turn
        taught, so they can resurface in mistake/vocab review."""
        for i in (1, 2, 3):
            word = str(values.get(f"word_{i}", "")).strip()
            if word:
                self.repos.add_vocabulary_item(
                    user_id, word, values.get(f"definition_{i}"), values.get(f"example_{i}"), level
                )

    # ---- context formatting --------------------------------------------
    @staticmethod
    def _format_history(messages: list) -> str:
        """Format recent turns as "Learner:/Tutor:" lines for the prompt (first
        line of each message, truncated), or "(none)" when there is no history."""
        if not messages:
            return "(none)"
        lines = []
        for m in messages:
            who = "Learner" if m["role"] == "user" else "Tutor"
            content = m["content"].splitlines()[0][:200] if m["content"] else ""
            lines.append(f"{who}: {content}")
        return "\n".join(lines)

    @staticmethod
    def _format_mistakes(rows: list) -> str:
        """Format saved mistakes as "You wrote ... -> Correct ..." lines for the
        mistake-review prompt."""
        lines = []
        for r in rows:
            expl = f" ({r['explanation']})" if r.get("explanation") else ""
            lines.append(f'- You wrote: "{r["original_sentence"]}" -> Correct: "{r["corrected_sentence"]}".{expl}')
        return "\n".join(lines)

    @staticmethod
    def _format_words(rows: list) -> str:
        """Format saved vocabulary as "word: definition (e.g. example)" lines for
        the review prompt."""
        lines = []
        for w in rows:
            ex = f" (e.g. {w['example']})" if w.get("example") else ""
            lines.append(f'- {w["word"]}: {w.get("definition") or ""}{ex}')
        return "\n".join(lines)

    # ---- borderline classifier -----------------------------------------
    def _is_borderline(self, text: str) -> bool:
        """Cheap heuristic gate for the LLM safety classifier: only long-enough
        messages that mention online/media hint words are worth the extra call."""
        words = text.split()
        if len(words) < 4:
            return False
        hints = ("online", "internet", "app", "phone", "watch", "read", "play", "show", "post", "share")
        return any(h in text.lower() for h in hints)

    async def _classify(self, text: str) -> str:
        """Ask the model the one-word safety verdict for borderline input, mapping
        it to allow / redirect_restricted / redirect_non_educational. Fails open
        (allow) since the post-filter still guards the output."""
        prompt = self.prompts.build_classifier_prompt(text)
        try:
            raw = await self.model.generate(prompt, GenerateOptions(max_tokens=4, temperature=0.0))
        except Exception:
            return "allow"  # fail open here; post-filter still guards output
        token = raw.strip().lower()
        if "restricted" in token:
            return "redirect_restricted"
        if "non_educational" in token or "noneducational" in token:
            return "redirect_non_educational"
        return "allow"

    # ---- helpers --------------------------------------------------------
    def _blocked(self, user_id, session_id, mode, raw_text, reason, rule, save_history) -> ChatResponse:
        """Log the blocked attempt (for review/audit) and return the canned
        blocked-template response for `reason`."""
        self.repos.add_blocked(user_id, raw_text, reason, rule)
        return self._template_response(user_id, session_id, mode, reason, blocked=True, save_history=save_history)

    def _template_response(self, user_id, session_id, mode, reason, blocked, save_history=True) -> ChatResponse:
        """Build a canned-message ChatResponse for `reason` (block notice, identity,
        model_unavailable, etc.), optionally recording it as a tutor message."""
        message = self.rules.template(reason)
        if save_history:
            self.repos.add_message(user_id, session_id, "tutor", message, was_blocked=blocked)
        return ChatResponse(session_id=session_id, mode=mode, blocked=blocked,
                            block_reason=reason if blocked else None, display_text=message,
                            speech_text=message, result=None)

    @staticmethod
    def _event(resp: ChatResponse, type_: str) -> dict:
        """Flatten a ChatResponse into a streaming event dict of the given type."""
        return {
            "type": type_,
            "session_id": resp.session_id,
            "mode": resp.mode,
            "blocked": resp.blocked,
            "block_reason": resp.block_reason,
            "display_text": resp.display_text,
            "speech_text": resp.speech_text,
            "result": resp.result if resp.result else None,
        }
