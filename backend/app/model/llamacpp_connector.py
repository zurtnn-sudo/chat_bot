"""llama-cpp-python connector with a worker pool.

Runs one or more GGUF model instances IN-PROCESS (no separate server). Each
worker is an independent llama.cpp context; a request checks out a free worker,
runs its (blocking, threaded) generation, and returns it. With n_workers == 1
this is fully serialized (one context is not concurrency-safe); with n_workers
> 1 — typically on a GPU server with enough VRAM — up to N generations run at
once. Constrained JSON via a GBNF grammar compiled from the mode's schema.

Degrades gracefully: if llama-cpp-python isn't installed or the .gguf is missing,
the connector reports unavailable and the engine returns the friendly fallback.
"""
from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from typing import AsyncIterator, List, Optional

from .connector import GenerateOptions, ModelConnector, RuntimeStatus


class _Worker:
    """One pool slot: holds a lazily-loaded llama.cpp context (or its load error)."""

    def __init__(self, idx: int):
        self.idx = idx
        self.llm = None
        self.load_error: Optional[str] = None


class LlamaCppConnector(ModelConnector):
    """In-process GGUF runtime with a pool of N independent llama.cpp contexts."""

    def __init__(
        self,
        model_path: Path,
        n_ctx: int = 4096,
        n_threads: Optional[int] = None,
        n_threads_batch: Optional[int] = None,
        n_gpu_layers: int = 0,
        n_workers: int = 1,
        verbose: bool = False,
    ):
        """Store model path and runtime params and pre-allocate `n_workers` worker
        slots; the contexts themselves load lazily (see _load_worker)."""
        self.model_path = Path(model_path)
        self.n_ctx = n_ctx
        self.n_threads = n_threads
        self.n_threads_batch = n_threads_batch
        self.n_gpu_layers = n_gpu_layers
        self.verbose = verbose
        self.n_workers = max(1, n_workers)
        self._workers: List[_Worker] = [_Worker(i) for i in range(self.n_workers)]
        self._pool: Optional[asyncio.Queue] = None  # lazily created in an async context

    # ---- loading (per worker, runs in a thread) -------------------------
    def _load_worker(self, w: _Worker) -> None:
        """Load this worker's GGUF context once (idempotent). On any failure it
        records w.load_error instead of raising, so the connector degrades to
        'unavailable' rather than crashing."""
        if w.llm is not None or w.load_error is not None:
            return
        try:
            from llama_cpp import Llama
        except Exception as e:  # pragma: no cover
            w.load_error = f"llama-cpp-python not installed ({e})"
            return
        if not self.model_path.exists():
            w.load_error = f"model file not found: {self.model_path}"
            return
        try:
            w.llm = Llama(
                model_path=str(self.model_path), n_ctx=self.n_ctx, n_threads=self.n_threads,
                n_threads_batch=self.n_threads_batch, n_gpu_layers=self.n_gpu_layers, verbose=self.verbose,
            )
            try:
                from llama_cpp import LlamaRAMCache
                w.llm.set_cache(LlamaRAMCache(capacity_bytes=512 * 1024 * 1024))
            except Exception:
                pass  # prompt-prefix cache is an optimization only
        except Exception as e:  # pragma: no cover
            w.load_error = f"failed to load model: {e}"

    def _build_grammar(self, options: GenerateOptions):
        """Compile the response_format JSON schema to a GBNF grammar (None if the
        request is unconstrained free text)."""
        if options.response_format is None:
            return None
        from llama_cpp import LlamaGrammar
        return LlamaGrammar.from_json_schema(json.dumps(options.response_format))

    # ---- pool ----------------------------------------------------------
    async def _ensure_pool(self) -> None:
        """Lazily create the worker queue inside a running loop (can't be built at
        __init__ time, which may run before any event loop exists)."""
        if self._pool is None:
            self._pool = asyncio.Queue()
            for w in self._workers:
                self._pool.put_nowait(w)

    async def _acquire(self) -> _Worker:
        """Check out a free worker, awaiting one if all are busy (serializes use of
        each non-concurrency-safe context)."""
        await self._ensure_pool()
        return await self._pool.get()

    def _release(self, w: _Worker) -> None:
        """Return a worker to the pool so the next request can use it."""
        if self._pool is not None:
            self._pool.put_nowait(w)

    def available_slots(self) -> int:
        """Number of idle workers (free generation slots) right now."""
        return self._pool.qsize() if self._pool is not None else self.n_workers

    # ---- generation ----------------------------------------------------
    def _generate_sync(self, w: _Worker, prompt: str, options: GenerateOptions) -> str:
        """Blocking generation on one worker (run in a thread by `generate`)."""
        self._load_worker(w)
        if w.llm is None:
            raise RuntimeError(w.load_error or "model not loaded")
        out = w.llm.create_completion(
            prompt=prompt, max_tokens=options.max_tokens, temperature=options.temperature,
            stop=options.stop or [], grammar=self._build_grammar(options),
        )
        return out["choices"][0]["text"]

    async def generate(self, prompt: str, options: GenerateOptions) -> str:
        """Acquire a worker, run the blocking generation off the event loop, and
        always release the worker."""
        w = await self._acquire()
        try:
            return await asyncio.to_thread(self._generate_sync, w, prompt, options)
        finally:
            self._release(w)

    async def generate_stream(self, prompt: str, options: GenerateOptions) -> AsyncIterator[str]:
        """Hold one worker for the whole stream. On early consumer break we wait
        for the worker thread to finish before releasing it, so the next request
        can never run concurrently on the same context."""
        w = await self._acquire()
        try:
            await asyncio.to_thread(self._load_worker, w)
            if w.llm is None:
                raise RuntimeError(w.load_error or "model not loaded")

            grammar = self._build_grammar(options)
            queue: asyncio.Queue = asyncio.Queue()
            loop = asyncio.get_running_loop()

            def worker():
                """Run the blocking streaming completion in a thread, forwarding each
                chunk (and a final end/error marker) to the async queue."""
                try:
                    for chunk in w.llm.create_completion(
                        prompt=prompt, max_tokens=options.max_tokens, temperature=options.temperature,
                        stop=options.stop or [], grammar=grammar, stream=True,
                    ):
                        text = chunk["choices"][0]["text"]
                        if text:
                            loop.call_soon_threadsafe(queue.put_nowait, ("data", text))
                except Exception as e:  # pragma: no cover
                    loop.call_soon_threadsafe(queue.put_nowait, ("error", str(e)))
                finally:
                    loop.call_soon_threadsafe(queue.put_nowait, ("end", None))

            thread = threading.Thread(target=worker, daemon=True)
            thread.start()
            try:
                while True:
                    kind, value = await queue.get()
                    if kind == "data":
                        yield value
                    elif kind == "error":
                        raise RuntimeError(value)
                    else:
                        break
            finally:
                await asyncio.to_thread(thread.join)
        finally:
            self._release(w)

    # ---- status --------------------------------------------------------
    async def check_model_available(self) -> bool:
        """Warm all workers (server startup) and report whether at least one is
        loaded. For n_workers == 1 this loads a single model."""
        await self._ensure_pool()
        await asyncio.gather(*[asyncio.to_thread(self._load_worker, w) for w in self._workers])
        return any(w.llm is not None for w in self._workers)

    async def get_runtime_status(self) -> RuntimeStatus:
        """Report readiness and how many workers loaded (or the first load error)."""
        ok = await self.check_model_available()
        loaded = sum(1 for w in self._workers if w.llm is not None)
        err = next((w.load_error for w in self._workers if w.load_error), None)
        detail = f"ready ({loaded}/{self.n_workers} workers)" if ok else (err or "not loaded")
        return RuntimeStatus("llamacpp", ok, self.model_path.name, detail)
