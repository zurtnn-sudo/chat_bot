# GPU Guide — Offline English & Coding Tutor

**How this project is built, every line of code that touches the GPU, and exactly
how to turn GPU acceleration on.**

---

## 0. Short answer: can the GPU be used?

**Yes — the code fully supports it, but it is OFF in the shipped install.**

The GPU is not disabled by a missing feature; it is disabled by two defaults and
one packaging choice. Nothing in the application code needs to be modified.

| Component | GPU code path | Status as shipped | How to enable |
|---|---|---|---|
| **LLM** (Qwen2.5-7B GGUF) | ✅ Fully wired, `config → factory → connector → llama.cpp` | ❌ Off — `n_gpu_layers = 0`, **and the bundled wheel is a CPU-only AVX2 build** | Install the CUDA wheel + pass `--n-gpu-layers 99` |
| **STT** (Whisper) | ✅ Fully wired, `device` passed to `WhisperModel` | ❌ Off — `whisper_device = "cpu"` | `--whisper-device cuda` + cuDNN/cuBLAS DLLs |
| **TTS** (Piper) | ❌ **No GPU path exists in the code** | ❌ CPU only | Requires a code change + `onnxruntime-gpu` (not worth it — see §3.7) |

> **The critical gotcha:** `--n-gpu-layers` is passed to `llama.cpp` unconditionally.
> If the installed wheel has no CUDA backend compiled in, llama.cpp **silently
> ignores the flag and runs on CPU** — no error, no warning. Swapping the wheel is
> the real work; the flag alone does nothing. See §4.2 and §5.

---

## Part 1 — Project development method

Understanding *how* the project is built explains *why* enabling the GPU needs no
code change.

### 1.1 Two-process architecture

```
┌────────────────────────────┐        HTTP / SSE        ┌──────────────────────────────┐
│  Electron + React 19 client│ ───────────────────────▶ │  Python 3.10 FastAPI backend │
│  (thin — no model, no      │  bearer token per user   │  LLM + STT + TTS + SQLite    │
│   Python sidecar spawned)  │ ◀─────────────────────── │  ← THIS is what uses the GPU │
└────────────────────────────┘                          └──────────────────────────────┘
```

The client is deliberately thin ([`electron/src/main/main.js`](electron/src/main/main.js)
states *"No Python sidecar is spawned here"*). **All compute — and therefore all GPU
use — lives in the backend.** The client never needs to know a GPU exists.

### 1.2 Layered backend, with a connector abstraction at the bottom

```
main.py            FastAPI routes (/chat/stream, /stt, /tts, /runtime, /auth/*)
  └─ core/tutor_engine.py    orchestration: safety → prompt → generate → validate
       ├─ safety/            3-layer filter (pre-model, streaming, post-model)
       ├─ modes/registry.py  mode definitions as DATA (ModeSpec), not code
       └─ model/factory.py   ◀── maps Config to a connector
            ├─ llamacpp_connector.py   in-process GGUF   ← GPU-capable
            ├─ ollama_connector.py     external server   ← GPU-capable (Ollama's own)
            ├─ stt_connector.py        faster-whisper    ← GPU-capable
            └─ tts_connector.py        Piper / ONNX      ← CPU only
```

**This layering is the reason GPU support is free.** Hardware placement is a
*connector construction parameter*, not application logic. The engine, the safety
pipeline, the modes, and the routes have no idea whether inference ran on a CPU or
a GPU — they only ever see text.

### 1.3 Configuration method: CLI > environment variable > dataclass default

Every setting flows through one immutable frozen dataclass in
[`backend/app/config.py`](backend/app/config.py):

```python
@dataclass(frozen=True)
class Config:
    n_gpu_layers: int = 0      # ← the default that keeps the GPU off
```

built by `load_config()`, where each setting is declared once with its fallback chain:

```python
parser.add_argument("--n-gpu-layers", type=int,
                    default=int(os.environ.get("TUTOR_N_GPU_LAYERS", "0")))
#                                 └─ env var          └─ hard default
#   CLI flag wins over env var, which wins over the default.
```

Consequence: **GPU can be enabled three ways without editing a file** — a CLI flag,
an environment variable, or a `.bat` wrapper. This is why §4 is a install-and-run
procedure rather than a patch.

### 1.4 Graceful degradation as a design rule

Every connector records load failures instead of raising. From
[`llamacpp_connector.py`](backend/app/model/llamacpp_connector.py):

```python
except Exception as e:
    w.load_error = f"failed to load model: {e}"   # recorded, NOT raised
```

The server always starts; `GET /runtime` reports what is and isn't available, and
the UI hides features accordingly. **Relevant to GPU work:** a bad GPU
configuration (out-of-memory, missing driver) surfaces as a `/runtime` error string
and an automatic fallback, not a crashed server.

### 1.5 Data-driven extension (no engine changes)

A learning mode is a `ModeSpec` in [`backend/app/modes/registry.py`](backend/app/modes/registry.py)
plus a prompt template and a JSON schema under [`content/`](content/). Model output
is constrained to that schema by a **GBNF grammar** compiled per request. This
matters for GPU tuning — see §5.4, grammar sampling stays on the CPU.

### 1.6 Offline packaging method

The defining constraint: the app must install on an air-gapped Windows machine.

- Every wheel is vendored in [`dependency_programe/wheels/`](dependency_programe/wheels/),
  installed by [`setup_offline.bat`](setup_offline.bat) with `pip --no-index`.
- `llama-cpp-python` is a **custom local build** — the stock PyPI wheel uses AVX512
  and crashes with `0xc000001d` on 12th-gen Intel CPUs. See
  [`scripts/build_llamacpp_wheel.bat`](scripts/build_llamacpp_wheel.bat).
- Model weights are **not** in git (see [`models/README.md`](models/README.md)).

**This is the actual reason the GPU is off:** the vendored wheel was compiled for
CPU only. §4 replaces exactly that one wheel.

### 1.7 Quality gate

```bat
cd backend
.venv\Scripts\python.exe tests\eval\run_eval.py --modes --runtime llamacpp
```

Golden-set suites for safety, meta-detection, and each mode
([`backend/tests/eval/`](backend/tests/eval/)); non-zero exit on failure. **Run this
before and after enabling the GPU** — output must be identical. GPU changes speed,
never content.

---

## Part 2 — Every code section that uses the GPU

### 2.1 The one line that actually does it

[`backend/app/model/llamacpp_connector.py:74-77`](backend/app/model/llamacpp_connector.py#L74-L77)

```python
w.llm = Llama(
    model_path=str(self.model_path), n_ctx=self.n_ctx, n_threads=self.n_threads,
    n_threads_batch=self.n_threads_batch, n_gpu_layers=self.n_gpu_layers, verbose=self.verbose,
    #                                    ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    #  THE GPU SWITCH. Number of transformer layers moved into VRAM.
    #    0  = every layer on CPU (the shipped default)
    #    N  = first N layers on GPU, the rest on CPU  (partial offload)
    #    99 = "all of them" — idiomatic value meaning more layers than the model has
    #
    #  Qwen2.5-7B has 28 layers; 29 covers all layers + the output head.
    #
    #  ⚠ This parameter is accepted and SILENTLY IGNORED if the installed
    #    llama-cpp-python was compiled without a GPU backend (-DGGML_CUDA=ON).
    #    That is the case for the wheel bundled in dependency_programe/wheels/.
)
```

Everything below is the plumbing that feeds this one argument.

### 2.2 Config layer — declaration and defaults

[`backend/app/config.py:59-65`](backend/app/config.py#L59-L65)

```python
# llama-cpp-python (runtime == "llamacpp"): in-process GGUF.
model_path: Path = _REPO_ROOT / "models" / "qwen2.5-7b-instruct-q5_k_m.gguf"
n_ctx: int = 4096
n_threads: int = 0               # 0 -> auto (tuned per CPU in model.factory)
n_threads_batch: int = 0         # 0 -> auto (more cores for prompt processing)
n_gpu_layers: int = 0            # ← GPU OFF BY DEFAULT. Deliberate: the shipped
                                 #   CPU-only wheel would ignore it anyway, and
                                 #   CPU is the guaranteed-working fallback.
n_workers: int = 1               # ← Each worker holds a FULL model copy.
                                 #   On GPU, worker count is bounded by VRAM:
                                 #   2 workers on a 7B Q5_K_M needs ~12 GB.
```

[`backend/app/config.py:70-73`](backend/app/config.py#L70-L73) — the speech-to-text GPU knobs:

```python
stt_runtime: str = "faster-whisper"
whisper_model_dir: Path = _REPO_ROOT / "models" / "whisper" / "medium.en"
whisper_device: str = "cpu"           # ← "cpu" | "cuda"  — second GPU switch
whisper_compute_type: str = "int8"    # ← int8 is a CPU-oriented choice.
                                      #   On CUDA use "float16" instead: int8 on
                                      #   GPU gives up accuracy for no real speed win.
```

[`backend/app/config.py:113-118`](backend/app/config.py#L113-L118) — CLI/env exposure:

```python
parser.add_argument("--n-gpu-layers", type=int, default=int(os.environ.get("TUTOR_N_GPU_LAYERS", "0")))
parser.add_argument("--n-workers",    type=int, default=int(os.environ.get("TUTOR_N_WORKERS", "1")))
parser.add_argument("--whisper-device",       default=os.environ.get("TUTOR_WHISPER_DEVICE", "cpu"))
parser.add_argument("--whisper-compute-type", default=os.environ.get("TUTOR_WHISPER_COMPUTE_TYPE", "int8"))
#  Every GPU setting is reachable from the command line AND the environment,
#  so enabling the GPU never requires editing source.
```

### 2.3 Factory layer — Config to connector

[`backend/app/model/factory.py:34-48`](backend/app/model/factory.py#L34-L48)

```python
def build_connector(config: Config) -> ModelConnector:
    if config.runtime == "ollama":
        # Alternative GPU path: Ollama detects and uses the GPU by ITSELF.
        # No n_gpu_layers needed — offload is managed by the Ollama server.
        return OllamaConnector(config.ollama_url, config.model_name)
    if config.runtime == "llamacpp":
        return LlamaCppConnector(
            model_path=config.model_path,
            n_ctx=config.n_ctx,
            n_threads=config.n_threads or _auto_threads(),
            n_threads_batch=config.n_threads_batch or _auto_threads_batch(),
            n_gpu_layers=config.n_gpu_layers,   # ← GPU setting forwarded here
            n_workers=config.n_workers,         # ← VRAM multiplier forwarded here
        )
```

Note this factory is shared by the FastAPI app **and** the eval harness, so both
build the runtime identically — evaluating on GPU tests the same code path users hit.

[`backend/app/model/factory.py:18-31`](backend/app/model/factory.py#L18-L31) — CPU thread
auto-tuning, whose meaning **changes** under GPU:

```python
def _auto_threads() -> int:
    """Token generation is memory-bandwidth bound; ... Cap at 8."""
    logical = os.cpu_count() or 8
    return max(4, min(8, logical // 2))
# ── GPU NOTE ──────────────────────────────────────────────────────────────
# These heuristics assume CPU inference. With FULL offload (all 28 layers in
# VRAM) thread count barely matters — the CPU only runs sampling and the GBNF
# grammar check. With PARTIAL offload it still matters a lot, because the
# non-offloaded layers execute on these threads. Leave at auto unless profiling.
```

[`backend/app/model/factory.py:51-62`](backend/app/model/factory.py#L51-L62) — STT device forwarding:

```python
def build_stt_connector(config: Config) -> STTConnector:
    if config.stt_runtime == "off":
        return DisabledSTTConnector()
    if config.stt_runtime == "faster-whisper":
        return FasterWhisperConnector(
            model_dir=config.whisper_model_dir,
            device=config.whisper_device,             # ← "cpu" or "cuda"
            compute_type=config.whisper_compute_type, # ← "int8" or "float16"
        )
```

### 2.4 LLM connector — storage, worker pool, and VRAM implications

[`backend/app/model/llamacpp_connector.py:36-56`](backend/app/model/llamacpp_connector.py#L36-L56)

```python
def __init__(self, model_path, n_ctx=4096, n_threads=None, n_threads_batch=None,
             n_gpu_layers: int = 0,   # ← received from the factory
             n_workers: int = 1, verbose: bool = False):
    self.n_gpu_layers = n_gpu_layers  # ← stored; consumed in _load_worker (§2.1)
    self.verbose = verbose            # ← ⚠ False HIDES llama.cpp's offload log.
                                      #   Set True once to confirm GPU is active (§5).
    self.n_workers = max(1, n_workers)
    self._workers = [_Worker(i) for i in range(self.n_workers)]
    # ── VRAM WARNING ──────────────────────────────────────────────────────
    # Each _Worker lazily loads its OWN independent llama.cpp context. With
    # n_gpu_layers > 0, EVERY worker's weights are loaded into VRAM separately.
    #   n_workers=1, Q5_K_M 7B  →  ~6.2 GB VRAM   (fits an 8 GB card)
    #   n_workers=2, Q5_K_M 7B  →  ~12.4 GB VRAM  (needs 16 GB)
    # Raise n_workers only for concurrent LAN users AND only if VRAM allows.
```

[`backend/app/model/llamacpp_connector.py:78-82`](backend/app/model/llamacpp_connector.py#L78-L82) —
prompt cache, host RAM not VRAM:

```python
try:
    from llama_cpp import LlamaRAMCache
    w.llm.set_cache(LlamaRAMCache(capacity_bytes=512 * 1024 * 1024))
except Exception:
    pass  # prompt-prefix cache is an optimization only
# ── GPU NOTE ──────────────────────────────────────────────────────────────
# LlamaRAMCache lives in HOST RAM and does not consume VRAM. It caches prompt
# prefixes to skip re-prefilling the long few-shot + history preamble. It is
# doing heavy lifting to mask slow CPU prefill; once on GPU, prefill is fast
# enough that you depend on it far less. Keep it — it is still free speed.
```

[`backend/app/model/llamacpp_connector.py:94-116`](backend/app/model/llamacpp_connector.py#L94-L116) —
the pool. One llama.cpp context is **not** concurrency-safe, so a request checks a
worker out and returns it. With `n_workers=1` all generation is serialized; this is
unchanged by the GPU (the GPU makes each request faster, not parallel).

[`backend/app/model/llamacpp_connector.py:193-199`](backend/app/model/llamacpp_connector.py#L193-L199) —
status reporting, and its blind spot:

```python
async def get_runtime_status(self) -> RuntimeStatus:
    ok = await self.check_model_available()
    loaded = sum(1 for w in self._workers if w.llm is not None)
    err = next((w.load_error for w in self._workers if w.load_error), None)
    detail = f"ready ({loaded}/{self.n_workers} workers)" if ok else (err or "not loaded")
    return RuntimeStatus("llamacpp", ok, self.model_path.name, detail)
# ── GPU NOTE ──────────────────────────────────────────────────────────────
# ⚠ This does NOT report whether layers were offloaded. A CPU-only load and a
#   fully-offloaded GPU load both report "ready (1/1 workers)". You cannot use
#   /runtime to confirm the GPU is active — use the verbose log in §5 instead.
#   See §7 for a suggested improvement.
```

### 2.5 STT connector — the second real GPU path

[`backend/app/model/stt_connector.py:46-49`](backend/app/model/stt_connector.py#L46-L49) and
[`:70-71`](backend/app/model/stt_connector.py#L70-L71)

```python
def __init__(self, model_dir: Path, device: str = "cpu", compute_type: str = "int8", beam_size: int = 5):
    self.device = device                  # ← "cuda" moves Whisper onto the GPU
    self.compute_type = compute_type      # ← use "float16" when device="cuda"
...
    self._model = WhisperModel(str(self.model_dir), device=self.device,
                               compute_type=self.compute_type)
    # ── GPU NOTE ──────────────────────────────────────────────────────────
    # CTranslate2's PyPI Windows wheel DOES include CUDA support, so no rebuild
    # is needed here — unlike llama-cpp-python. BUT it dynamically loads cuDNN
    # and cuBLAS DLLs that are NOT bundled in dependency_programe/. Without them
    # this raises, is caught, and STT degrades to "unavailable" (mic icon hidden).
```

### 2.6 The connectors' shared contract

[`backend/app/model/connector.py`](backend/app/model/connector.py) defines the abstract
interface. **It contains no GPU concepts at all** — that is the point. Device
placement is a construction detail of an implementation, never part of the contract,
which is why `tutor_engine.py`, the safety pipeline, and the routes are all
untouched by GPU work.

### 2.7 TTS — no GPU path exists

[`backend/app/model/tts_connector.py:68`](backend/app/model/tts_connector.py#L68)

```python
self._voice = PiperVoice.load(str(self.voice_path))
# ── NO GPU ────────────────────────────────────────────────────────────────
# piper-tts accepts use_cuda=..., but this call does NOT pass it — CPU always.
# Also: requirements.txt pins plain `onnxruntime` (CPU package), not
# `onnxruntime-gpu`, so even passing use_cuda=True would fail without swapping
# that package too.
#
# RECOMMENDATION: leave it. Piper synthesizes far faster than real time on CPU
# (~61 MB model). It is not a bottleneck; GPU would add packaging pain for a
# latency win nobody can perceive.
```

### 2.8 Packaging code that blocks the GPU

[`scripts/build_llamacpp_wheel.bat:9`](scripts/build_llamacpp_wheel.bat#L9) — **the root cause:**

```bat
set "CMAKE_ARGS=-DGGML_NATIVE=OFF -DGGML_AVX512=OFF -DGGML_AVX2=ON -DGGML_AVX=ON -DGGML_FMA=ON -DGGML_F16C=ON"
REM  ^ CPU instruction sets only. There is NO -DGGML_CUDA=ON here, so the
REM    resulting wheel in dependency_programe/wheels/ has no CUDA backend at all
REM    and ignores n_gpu_layers entirely. §4 replaces this wheel with a prebuilt
REM    CUDA one, so this script does NOT need to be run or modified.
```

[`run_server.bat:17`](run_server.bat#L17) — the normal launcher, which never enables GPU:

```bat
".venv\Scripts\python.exe" -m app.main --runtime llamacpp --port %PORT%
REM  ^ no --n-gpu-layers. See §4.3 for the GPU launcher.
```

### 2.9 Complete index of GPU-relevant locations

| File | Lines | What it does |
|---|---|---|
| [`llamacpp_connector.py`](backend/app/model/llamacpp_connector.py#L74-L77) | 74-77 | **The actual GPU call** — `Llama(n_gpu_layers=...)` |
| [`llamacpp_connector.py`](backend/app/model/llamacpp_connector.py#L44) | 44 | `verbose=False` — hides the offload confirmation log |
| [`llamacpp_connector.py`](backend/app/model/llamacpp_connector.py#L52-L55) | 52-55 | Stores `n_gpu_layers`; allocates workers (VRAM multiplier) |
| [`llamacpp_connector.py`](backend/app/model/llamacpp_connector.py#L79-L80) | 79-80 | `LlamaRAMCache` — host RAM, not VRAM |
| [`llamacpp_connector.py`](backend/app/model/llamacpp_connector.py#L193-L199) | 193-199 | Status — does **not** report device |
| [`config.py`](backend/app/config.py#L64-L65) | 64-65 | `n_gpu_layers = 0`, `n_workers = 1` defaults |
| [`config.py`](backend/app/config.py#L72-L73) | 72-73 | `whisper_device`, `whisper_compute_type` defaults |
| [`config.py`](backend/app/config.py#L113-L118) | 113-118 | CLI flags + env vars for all GPU settings |
| [`config.py`](backend/app/config.py#L149-L153) | 149-153 | Values assembled into the frozen `Config` |
| [`factory.py`](backend/app/model/factory.py#L44-L46) | 44-46 | Forwards `n_gpu_layers` / `n_workers` |
| [`factory.py`](backend/app/model/factory.py#L18-L31) | 18-31 | CPU thread heuristics (meaning changes under GPU) |
| [`factory.py`](backend/app/model/factory.py#L59-L60) | 59-60 | Forwards Whisper `device` / `compute_type` |
| [`stt_connector.py`](backend/app/model/stt_connector.py#L70-L71) | 70-71 | `WhisperModel(device=...)` — GPU call for STT |
| [`tts_connector.py`](backend/app/model/tts_connector.py#L68) | 68 | Piper — **no** GPU path |
| [`build_llamacpp_wheel.bat`](scripts/build_llamacpp_wheel.bat#L9) | 9 | CPU-only `CMAKE_ARGS` — the root cause |
| [`requirements.txt`](backend/requirements.txt) | — | `llama-cpp-python==0.3.25` pin (matched by the CUDA wheel) |

---

## Part 3 — Enabling the GPU: step-by-step guide

### 3.1 Requirements

| Requirement | Detail |
|---|---|
| GPU | NVIDIA, **8 GB VRAM or more** for full offload of Qwen2.5-7B Q5_K_M |
| Driver | New enough for CUDA 12.4 — Windows **≥ 551.x**. Check with `nvidia-smi` |
| CUDA Toolkit | **Not required.** The prebuilt wheel bundles its own CUDA runtime |
| Compiler | **Not required.** No source build needed |
| Internet | Once, for the wheel download (~300 MB) |

Confirm the GPU is visible before starting:

```bat
nvidia-smi
```

If this reports "not recognized", the driver is missing — install it first. **A GPU
driver cannot be pip-installed**, so this step breaks the project's usual
"everything bundled" guarantee and must be done on the target machine.

### 3.2 VRAM budget

Qwen2.5-7B is 28 layers and uses grouped-query attention (only 4 KV heads), which
keeps the KV cache unusually small:

| Component | Size |
|---|---|
| Q5_K_M weights | ~5.4 GB |
| KV cache @ `n_ctx=4096`, f16 | ~0.23 GB |
| Compute buffers | ~0.3–0.5 GB |
| **Total, full offload** | **~6.2 GB** |

| Your VRAM | Recommendation |
|---|---|
| **8 GB+** | Full offload, keep Q5_K_M. `--n-gpu-layers 99` |
| **6 GB** | Switch to a Q4_K_M GGUF (~4.7 GB) and still offload fully — better than partial offload at Q5 |
| **4 GB** | Partial offload only (~16-20 layers). Modest gain |
| **< 4 GB** | Not worth the effort; stay on CPU |

### 3.3 Installation

```bat
:: 1. Normal offline setup first — builds backend\.venv from the bundled wheels.
setup_offline.bat

:: 2. Replace ONLY the llama-cpp-python wheel with the CUDA build.
::    Same version (0.3.25), so requirements.txt stays valid and no other
::    package is touched. --no-deps prevents pip from disturbing the pinned set.
backend\.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps ^
    --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cu124 ^
    llama-cpp-python==0.3.25
```

> **Why this is safe:** `llama_cpp_python-0.3.25-py3-none-win_amd64.whl` exists in the
> CUDA index at the *exact* version this project pins. You are swapping the compiled
> backend, not upgrading the library, so the `Llama(...)` and
> `LlamaGrammar.from_json_schema(...)` calls in
> [`llamacpp_connector.py`](backend/app/model/llamacpp_connector.py) are unchanged.

### 3.4 Running with the GPU

```bat
backend\.venv\Scripts\python.exe -m app.main --runtime llamacpp --port 8770 --n-gpu-layers 99
```

Or create **`run_server_gpu.bat`** next to [`run_server.bat`](run_server.bat):

```bat
@echo off
REM Start the tutor backend with full GPU offload (all 28 layers + output head).
REM Requires the CUDA llama-cpp-python wheel — see GPU_README.md §3.3.
setlocal
set "PORT=8770"
set "ROOT=%~dp0"
cd /d "%ROOT%backend"
if not exist ".venv\Scripts\python.exe" (
  echo Backend is not set up yet. Run setup_offline.bat first.
  pause
  exit /b 1
)
echo Starting English Tutor backend [GPU] on http://127.0.0.1:%PORT%
".venv\Scripts\python.exe" -m app.main --runtime llamacpp --port %PORT% --n-gpu-layers 99
pause
```

Equivalent without any flag, using the environment:

```bat
set TUTOR_N_GPU_LAYERS=99
run_server.bat
```

**Leave `Config.n_gpu_layers = 0` in [`config.py`](backend/app/config.py#L64) alone.**
Keeping the default at CPU means [`run_server.bat`](run_server.bat) remains a working
fallback if the GPU or driver ever fails.

### 3.5 Verify the GPU is actually being used — do not skip this

Because `n_gpu_layers` is silently ignored by a CPU-only wheel, and because
`/runtime` cannot tell you (§2.4), you must check the llama.cpp load log once.

Temporarily set `verbose=True` at
[`llamacpp_connector.py:44`](backend/app/model/llamacpp_connector.py#L44), restart,
and look for:

```
ggml_cuda_init: found 1 CUDA devices:
  Device 0: NVIDIA GeForce RTX ..., compute capability 8.9
load_tensors: offloading 28 repeating layers to GPU
load_tensors: offloading output layer to GPU
load_tensors: offloaded 29/29 layers to GPU
```

| What you see | Meaning |
|---|---|
| `offloaded 29/29 layers to GPU` | ✅ Working correctly |
| `offloaded 20/29 layers to GPU` | ⚠ Partial — VRAM too small, or `--n-gpu-layers` too low |
| `offloaded 0/29` or no `ggml_cuda_init` line | ❌ CPU wheel still installed — redo §3.3 |

Cross-check with `nvidia-smi` while a reply generates: you should see ~6 GB used and
GPU utilization spiking. Set `verbose` back to `False` when satisfied.

### 3.6 Expected results

| Metric | CPU (i7-12700 class) | GPU (8 GB, full offload) |
|---|---|---|
| Generation | ~4-6 tok/s | ~40-50 tok/s |
| Prompt prefill | tens of tok/s | thousands of tok/s |
| **Time to first token** | tens of seconds (cold cache) | **under 1 second** |

The **time-to-first-token** improvement is the one users feel. The engine assembles
a large prompt (mode template + few-shot examples from
[`content/prompts/examples/`](content/prompts/examples/) + grounding content +
history), and prefilling that on CPU is what makes the app feel sluggish today. The
extra LLM call made by the borderline safety classifier — which emits ~2 tokens but
pays a full prefill — also becomes effectively free.

### 3.7 Optional: Whisper (speech-to-text) on GPU

Worth doing **after** the LLM is confirmed working, mainly for hands-free mode where
STT latency sits inside the conversational round trip.

```bat
backend\.venv\Scripts\python.exe -m app.main --runtime llamacpp --port 8770 ^
    --n-gpu-layers 99 --whisper-device cuda --whisper-compute-type float16
```

Use `float16`, not the CPU-oriented `int8` default. **Caveat:** CTranslate2 needs
cuDNN 9 and cuBLAS DLLs on `PATH`; these are *not* in
[`dependency_programe/`](dependency_programe/). If missing, `WhisperModel(...)` raises,
the error is caught at [`stt_connector.py:72-73`](backend/app/model/stt_connector.py#L72-L73),
and STT reports unavailable — the mic button disappears from the client. Check
`GET /runtime` if the mic vanishes after enabling this.

**Piper TTS stays on CPU** — no GPU path exists in the code and it isn't a
bottleneck (§2.7).

### 3.8 Alternative GPU path: the Ollama runtime

The project already ships a second, fully-working connector
([`ollama_connector.py`](backend/app/model/ollama_connector.py)) that supports both
streaming and schema-constrained output, and **Ollama does GPU offload automatically
with no build step**:

```bat
ollama pull qwen2.5:7b-instruct
backend\.venv\Scripts\python.exe -m app.main --runtime ollama --port 8770
```

`Config.model_name` already defaults to `qwen2.5:7b-instruct`, so this works as-is.

**When to use it:** as a 15-minute sanity check that your GPU delivers the expected
speedup, before committing to the wheel swap. **Why not to keep it:** it adds a
separate background service, re-downloads the model (Ollama's default tag is Q4_K_M,
not your Q5_K_M), and gives up the in-process worker pool and `LlamaRAMCache`. The
documented production runtime remains `llamacpp`.

---

## Part 4 — Tuning and troubleshooting

### 4.1 Tuning knobs, in order of impact

| Knob | Effect on GPU |
|---|---|
| `--n-gpu-layers` | Layers in VRAM. Use `99` for all; lower only if VRAM-constrained |
| `--n-ctx` | Context window. Larger = more KV cache VRAM (~56 KB/token). 4096 is a good default |
| `--n-workers` | **Multiplies VRAM by N.** Only raise for concurrent LAN users with headroom |
| `--n-threads` | Nearly irrelevant at full offload; still matters for partial offload |

### 4.2 Troubleshooting

| Symptom | Cause and fix |
|---|---|
| No speed change at all | The CPU wheel is still installed. Verify with §3.5; redo §3.3 |
| `CUDA out of memory` on load | Lower `--n-gpu-layers` (try 20), reduce `--n-ctx`, or use a Q4_K_M GGUF |
| Server starts, `/runtime` says model not loaded | Read the `detail` string — the load error is recorded, not raised (§1.4) |
| `0xc000001d` crash | The AVX512 CPU wheel got installed. Reinstall from bundled wheels per [DEPLOY_OFFLINE.md](DEPLOY_OFFLINE.md) |
| Mic button vanished after `--whisper-device cuda` | Missing cuDNN/cuBLAS DLLs. See §3.7, or drop back to `cpu` |
| Slower than the benchmarks suggest | GBNF grammar sampling runs on CPU over Qwen2.5's ~152k-token vocabulary, every step. Invisible at 5 tok/s, measurable at 50 |

### 4.3 Reverting to CPU

Drop the `--n-gpu-layers` flag and use [`run_server.bat`](run_server.bat). To fully
restore the original wheel:

```bat
backend\.venv\Scripts\python.exe -m pip install --no-index ^
    --find-links dependency_programe\wheels --force-reinstall llama-cpp-python
```

### 4.4 Suggested improvement: report the device in `/runtime`

The single most useful change would be extending
[`get_runtime_status()`](backend/app/model/llamacpp_connector.py#L193-L199) to include
the offloaded-layer count, so `GET /runtime` answers "am I on the GPU?" without
re-enabling verbose logging. Small change, saves a debugging session every time this
is deployed to new hardware.

---

## Summary

- **The GPU is usable today** — every code path exists and is wired end to end.
- **It is off** because of one default (`n_gpu_layers = 0`) and one packaging
  decision (a CPU-only compiled wheel). The wheel is the real blocker.
- **Enabling it requires no code changes** — a `pip install` of the CUDA wheel at the
  same pinned version, plus `--n-gpu-layers 99`.
- **Always verify offload happened** (§3.5); the flag fails silently otherwise.
- **Re-run the eval gate** (§1.7) after the switch: speed should change, output should not.
