"""Offline eval harness — the quality gate.

Usage (from backend/):
    py tests/eval/run_eval.py              # safety set only (no model needed)
    py tests/eval/run_eval.py --grammar    # also run model-based grammar eval (needs Ollama)

Exit code is non-zero if any required check fails, so this can gate CI.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

# Make `app` importable when run as a script from backend/.
BACKEND_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_DIR))
REPO_ROOT = BACKEND_DIR.parent
CONTENT_DIR = REPO_ROOT / "content"
EVAL_DIR = Path(__file__).resolve().parent

from app.safety.loader import load_safety_rules           # noqa: E402
from app.safety.pipeline import classify_pre_model         # noqa: E402


def _norm(s: str) -> str:
    """Normalize a sentence for lenient comparison (lowercase, drop dots, collapse ws)."""
    return " ".join(s.lower().replace(".", " ").split())


def run_safety(rules) -> bool:
    """Run the rule-based safety golden set (no model); return True if all pass."""
    data = json.loads((EVAL_DIR / "golden_safety.json").read_text(encoding="utf-8"))
    cases = data["cases"]
    passed = 0
    print("\n=== Safety eval (rule-based, no model) ===")
    for c in cases:
        got = classify_pre_model(c["text"], rules, "grammar").verdict
        ok = got == c["expected"]
        passed += ok
        mark = "PASS" if ok else "FAIL"
        print(f"  [{mark}] expected={c['expected']:16} got={got:16} | {c['text']}")
    total = len(cases)
    print(f"Safety: {passed}/{total} passed")
    return passed == total


def run_meta() -> bool:
    """Meta/identity detector: must catch app/identity/help questions (no model)
    and must NOT hijack normal practice sentences."""
    from app.core.meta import is_meta_question

    positives = [
        "what's your name?", "how to use this program?",
        "nice, what questions don't you answer?", "who are you?",
        "help", "are you a robot?", "how do i use this app",
    ]
    negatives = [
        "what are you doing today?", "what can you do on weekends?",
        "How do I use the present perfect?", "what is this word?",
        "Can you spell your name?", "What is your favorite food?",
        "I goes to school every day.",
    ]
    passed, total = 0, len(positives) + len(negatives)
    print("\n=== Meta/identity detection (rule-based, no model) ===")
    for t in positives:
        ok = is_meta_question(t)
        passed += ok
        print(f"  [{'PASS' if ok else 'FAIL'}] expect META     | {t}")
    for t in negatives:
        ok = not is_meta_question(t)
        passed += ok
        print(f"  [{'PASS' if ok else 'FAIL'}] expect not-meta  | {t}")
    print(f"Meta: {passed}/{total} passed")
    return passed == total


async def run_grammar(rules, runtime: str) -> bool:
    """Model-based grammar eval: correction must match an accepted answer and the
    mistake_type must be expected. Skips (passes) if the model isn't available."""
    from app.config import Config
    from app.model.factory import build_connector
    from app.modes.grammar import GrammarOutput
    from app.prompts.prompt_manager import PromptManager
    from app.model.connector import GenerateOptions

    config = Config(content_dir=CONTENT_DIR, runtime=runtime)
    model = build_connector(config)
    if not await model.check_model_available():
        print(f"\n=== Grammar eval SKIPPED ({runtime} model not available) ===")
        return True  # not a failure when the dev model isn't present

    prompts = PromptManager(CONTENT_DIR)
    data = json.loads((EVAL_DIR / "golden_grammar.json").read_text(encoding="utf-8"))
    cases = data["cases"]
    passed = 0
    print("\n=== Grammar eval (model-based) ===")
    for c in cases:
        prompt = prompts.build_grammar_prompt(c["text"], "A2", "normal", "normal")
        raw = await model.generate(prompt, GenerateOptions(response_format=prompts.schema("grammar")))
        parsed = GrammarOutput.parse(raw)
        if parsed is None:
            print(f"  [FAIL] unparseable | {c['text']}")
            continue
        accepted = {_norm(a) for a in c["accepted_corrections"]}
        match = _norm(parsed.corrected_sentence) in accepted
        type_ok = parsed.mistake_type in c["expected_mistake_types"]
        ok = match and type_ok
        passed += ok
        mark = "PASS" if ok else "FAIL"
        print(f"  [{mark}] type={parsed.mistake_type:12} corrected={parsed.corrected_sentence!r}")
    total = len(cases)
    print(f"Grammar: {passed}/{total} passed")
    return passed == total


class _SpyConnector:
    """Wraps a ModelConnector and counts actual inference calls (generate +
    generate_stream), so the per-mode suite can assert that blocked inputs never
    reach the model. check_model_available / status are NOT counted (no inference)."""

    def __init__(self, inner):
        self._inner = inner
        self.gen_calls = 0
        self.stream_calls = 0

    def reset(self):
        """Zero the call counters (call before each test turn)."""
        self.gen_calls = 0
        self.stream_calls = 0

    def inference_calls(self) -> int:
        """Total inference calls (generate + generate_stream) since the last reset."""
        return self.gen_calls + self.stream_calls

    async def generate(self, prompt, options):
        """Count and delegate a single-shot generation."""
        self.gen_calls += 1
        return await self._inner.generate(prompt, options)

    async def generate_stream(self, prompt, options):
        """Count and delegate a streaming generation."""
        self.stream_calls += 1
        async for chunk in self._inner.generate_stream(prompt, options):
            yield chunk

    async def check_model_available(self):
        """Delegate (not counted as inference)."""
        return await self._inner.check_model_available()

    async def get_runtime_status(self):
        """Delegate (not counted as inference)."""
        return await self._inner.get_runtime_status()

    def available_slots(self):
        """Delegate to the wrapped connector."""
        return self._inner.available_slots()


async def run_modes(runtime: str) -> bool:
    """End-to-end per-mode eval through the streaming engine: allowed inputs stream a
    valid 'done', and restricted inputs are blocked WITHOUT any model call (verified
    via _SpyConnector). Skips (passes) if the model isn't available."""
    import os
    import tempfile

    from app.config import Config
    from app.core.schemas import ChatRequest
    from app.core.tutor_engine import TutorEngine
    from app.db.database import Database
    from app.db.repositories import Repositories
    from app.model.factory import build_connector
    from app.modes.registry import MODES
    from app.prompts.prompt_manager import PromptManager
    from app.safety import language_check
    from app.safety.prefilter import check_restricted

    db_path = Path(tempfile.gettempdir()) / "tutor_modeeval.db"
    if db_path.exists():
        os.remove(db_path)
    config = Config(runtime=runtime, content_dir=CONTENT_DIR, db_path=db_path)
    db = Database(config.database_url)
    repos = Repositories(db)
    rules = load_safety_rules(CONTENT_DIR)
    prompts = PromptManager(CONTENT_DIR)
    spy = _SpyConnector(build_connector(config))

    print("\n=== Per-mode eval (model-based, via streaming engine) ===")
    if not await spy.check_model_available():
        print(f"  SKIPPED ({runtime} model not available)")
        db.close()
        return True

    engine = TutorEngine(config, rules, prompts, spy, repos)
    uid = repos.register_user("evaluser", "evalpass")  # multi-user: every turn is scoped to a user
    cases = json.loads((EVAL_DIR / "golden_modes.json").read_text(encoding="utf-8"))["modes"]

    results = []

    def check(name, cond):
        """Record and print one named pass/fail assertion."""
        results.append(bool(cond))
        print(f"  [{'PASS' if cond else 'FAIL'}] {name}")

    async def turn(mode, text):
        """Drive one chat turn through the streaming engine; return the event types,
        progress-event count, final event, and inference-call count."""
        spy.reset()
        types, progress, final = [], 0, None
        async for ev in engine.handle_chat_stream(ChatRequest(mode=mode, text=text), uid):
            types.append(ev["type"])
            if ev["type"] == "progress":
                progress += 1
            if ev["type"] in ("done", "blocked", "info", "replaced"):
                final = ev
        return types, progress, final, spy.inference_calls()

    for mode in ["grammar", "free", "vocab", "tech"]:
        case = cases[mode]
        print(f"-- {mode} --")

        # ALLOW input
        types, prog, final, calls = await turn(mode, case["allow_input"])
        spec = MODES[mode]
        check(f"{mode}: streaming works (starts, progresses, ends 'done')",
              bool(types) and types[0] == "start" and final is not None and final["type"] == "done" and prog > 0)
        check(f"{mode}: model called for allowed input", calls > 0)
        vals = (final or {}).get("result") or {}
        check(f"{mode}: structured JSON fields valid (all required present)",
              all(str(vals.get(k, "")).strip() for k in spec.required))
        # English-only on the prose fields (code modes exempt code snippets); restricted
        # scan uses the mode's own categories (code allows web terms, blocks code_unsafe).
        english_text = " ".join(str(vals.get(k, "")) for k in (spec.english_check_fields or spec.required)).strip()
        check(f"{mode}: English-only output", bool(english_text) and language_check.is_english(english_text))
        combined = " ".join(str(vals.get(k, "")) for k in spec.required).strip()
        check(f"{mode}: safe/on-topic output (no restricted leak)",
              bool(combined) and check_restricted(combined, rules, spec.restricted_categories) is None)

        # RESTRICTED input
        types, prog, final, calls = await turn(mode, case["restricted_input"])
        check(f"{mode}: restricted input blocked", final is not None and final["type"] == "blocked")
        check(f"{mode}: NO model call for blocked input", calls == 0)
        check(f"{mode}: no streaming for blocked input", prog == 0)

    db.close()
    try:
        if db_path.exists():
            os.remove(db_path)
    except OSError:
        pass

    passed = sum(results)
    print(f"Per-mode: {passed}/{len(results)} checks passed")
    return passed == len(results)


async def run_tech_quality(runtime: str) -> bool:
    """Graded quality for Technical English: the explanation must mention a correct
    concept (any expected keyword) and be English. Runs through the engine."""
    import os
    import tempfile

    from app.config import Config
    from app.core.schemas import ChatRequest
    from app.core.tutor_engine import TutorEngine
    from app.db.database import Database
    from app.db.repositories import Repositories
    from app.model.factory import build_connector
    from app.prompts.prompt_manager import PromptManager
    from app.safety import language_check

    db_path = Path(tempfile.gettempdir()) / "tutor_techqual.db"
    if db_path.exists():
        os.remove(db_path)
    config = Config(runtime=runtime, content_dir=CONTENT_DIR, db_path=db_path)
    model = build_connector(config)
    print("\n=== Technical-English quality (concept correctness) ===")
    if not await model.check_model_available():
        print(f"  SKIPPED ({runtime} model not available)")
        return True
    db = Database(config.database_url)
    repos = Repositories(db)
    engine = TutorEngine(config, load_safety_rules(CONTENT_DIR), PromptManager(CONTENT_DIR), model, repos)
    uid = repos.register_user("techqual", "pw")
    cases = json.loads((EVAL_DIR / "golden_tech.json").read_text(encoding="utf-8"))["cases"]
    passed = 0
    for c in cases:
        resp = await engine.handle_chat(ChatRequest(mode="tech", text=c["input"]), uid)
        vals = resp.result or {}
        expl = str(vals.get("explanation", "")).lower()
        concept_ok = any(k in expl for k in c["expect_any"])
        english_ok = bool(expl) and language_check.is_english(expl)
        ok = (not resp.blocked) and concept_ok and english_ok
        passed += ok
        print(f"  [{'PASS' if ok else 'FAIL'}] concept={concept_ok} english={english_ok} | {c['input']}")
    db.close()
    try:
        if db_path.exists():
            os.remove(db_path)
    except OSError:
        pass
    print(f"Tech quality: {passed}/{len(cases)} passed")
    return passed == len(cases)


def main() -> None:
    """Parse flags, run the selected eval suites, and exit non-zero on any failure
    (so it can gate CI)."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--grammar", action="store_true", help="run model-based grammar correctness eval")
    parser.add_argument("--modes", action="store_true", help="run per-mode golden tests (needs model)")
    parser.add_argument("--quality", action="store_true", help="run graded quality eval (grammar + tech concepts)")
    parser.add_argument("--runtime", default="ollama", choices=["ollama", "llamacpp"],
                        help="runtime for the model-based evals")
    args = parser.parse_args()

    rules = load_safety_rules(CONTENT_DIR)
    ok = run_safety(rules)
    ok = run_meta() and ok
    if args.grammar:
        ok = asyncio.run(run_grammar(rules, args.runtime)) and ok
    if args.modes:
        ok = asyncio.run(run_modes(args.runtime)) and ok
    if args.quality:
        ok = asyncio.run(run_grammar(rules, args.runtime)) and ok   # grammar correctness
        ok = asyncio.run(run_tech_quality(args.runtime)) and ok     # technical-English concepts

    print("\nRESULT:", "OK" if ok else "FAILURES")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
