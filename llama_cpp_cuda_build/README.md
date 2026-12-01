# Windows GPU build — llama-cpp-python 0.3.25

This folder builds a **Windows** virtualenv that contains **only** `llama-cpp-python==0.3.25`, compiled from source with CUDA:

```powershell
$env:CMAKE_ARGS = "-DGGML_CUDA=on"
$env:FORCE_CMAKE = "1"
```

Do **not** run this on Linux. A Linux machine cannot produce a Windows CUDA `.pyd`. Run it on the GPU PC.

A normal `pip install llama-cpp-python==0.3.25` installs a **CPU** wheel. `CMAKE_ARGS` is ignored unless you compile the `.tar.gz` (that is what the scripts here do).

## What is in this folder

| Path | Role |
|------|------|
| `build_llama_cuda_venv.bat` | Double-click this on Windows |
| `build_llama_cuda_venv.ps1` | Same build (PowerShell) |
| `llama_cpp_python-0.3.25.tar.gz` | Source. Not a finished GPU package |
| `build_deps/` | Windows wheels for cmake, ninja, numpy, etc. (offline) |
| `.venv/` | Created by the script. CUDA `llama-cpp-python` lands here |

## Prerequisites (Windows GPU PC)

1. **Python 3.10 64-bit** (the chat bot requires 3.10). Tick “Add python.exe to PATH”.
2. **Visual Studio 2022 Build Tools** with **Desktop development with C++**.
3. **NVIDIA CUDA Toolkit** so `nvcc` works in a **new** PowerShell:

   ```powershell
   nvcc --version
   ```

4. An NVIDIA driver new enough for that CUDA toolkit (`nvidia-smi`).

Internet is **not** required if this whole folder was copied intact (source + `build_deps`).

## Build

In File Explorer, open `llama_cpp_cuda_build` and double-click **`build_llama_cuda_venv.bat`**.

Or in PowerShell:

```powershell
cd <path>\chat_bot\llama_cpp_cuda_build
powershell -ExecutionPolicy Bypass -File .\build_llama_cuda_venv.ps1
```

The script:

1. Finds Python 3.10
2. Checks `nvcc`
3. Recreates `.venv`
4. Installs local build tools from `build_deps` (no PyPI)
5. Compiles `llama_cpp_python-0.3.25.tar.gz` with `GGML_CUDA=on`
6. Fails if `llama_supports_gpu_offload()` is not `True`

Compile time is often **5–20 minutes**. Success looks like:

```text
GPU offload supported: True
Done. Venv with ONLY llama-cpp-python 0.3.25 (CUDA) is at:
  ...\llama_cpp_cuda_build\.venv
```

## Use this venv with the chat bot

This kit does **not** install FastAPI or the rest of the tutor. It only builds CUDA `llama-cpp-python`.

**Option A — copy into the tutor venv**

```bat
backend\.venv\Scripts\python.exe -m pip uninstall -y llama-cpp-python
backend\.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps "%CD%\llama_cpp_cuda_build\.venv\Lib\site-packages\llama_cpp_python-0.3.25*.whl"
```

If pip did not leave a wheel, copy the `llama_cpp` package from `.venv\Lib\site-packages` into `backend\.venv\Lib\site-packages`, or install into the tutor venv by pointing the same script at `backend\.venv` (edit `$Venv` in the `.ps1`).

**Option B — start the tutor with this Python**

```bat
llama_cpp_cuda_build\.venv\Scripts\python.exe -m pip install --no-index --find-links dependency_programe\wheels -r backend\requirements.txt
```

Then start with GPU layers (required — default is CPU):

```bat
cd backend
..\llama_cpp_cuda_build\.venv\Scripts\python.exe -m app.main --runtime llamacpp --port 8770 --n-gpu-layers -1
```

`--n-gpu-layers 0` (and stock `run_server.bat`) keeps the model on CPU even after a CUDA build. Use `-1` or `99` to offload.

Confirm VRAM in another terminal with `nvidia-smi` while chatting.

## Manual commands (same as the script)

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-index --find-links build_deps cmake ninja scikit-build-core numpy diskcache jinja2 typing-extensions setuptools wheel

$env:CMAKE_ARGS = "-DGGML_CUDA=on"
$env:FORCE_CMAKE = "1"
$env:PIP_NO_INDEX = "1"

.\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-index --find-links build_deps --no-cache-dir --force-reinstall --no-binary llama-cpp-python .\llama_cpp_python-0.3.25.tar.gz

.\.venv\Scripts\python.exe -c "from llama_cpp import llama_cpp; print(llama_cpp.llama_supports_gpu_offload())"
```

`--no-binary llama-cpp-python` is required. Without it, pip installs a CPU wheel and ignores `CMAKE_ARGS`.

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| `Python 3.10 not found` | Install 64-bit 3.10 and reopen PowerShell |
| `nvcc not found` | Install CUDA Toolkit; reopen the terminal so `CUDA\bin` is on PATH |
| `nmake` / `CMAKE_C_COMPILER` | Install VS 2022 **C++** workload; use an “x64 Native Tools” prompt if needed |
| `GPU offload supported: False` | Still a CPU binary. Rebuild with `nvcc` visible and `CMAKE_ARGS=-DGGML_CUDA=on` |
| pip tries the internet | Keep `--no-index --find-links build_deps` and `--no-build-isolation` |
| Chat is slow / no VRAM | Pass `--n-gpu-layers -1` when starting the server |
| Out of GPU memory | Lower layers (e.g. `--n-gpu-layers 20`) or keep Whisper on CPU |

## Alternative (no compile)

If you cannot install Visual Studio + CUDA Toolkit, use a **prebuilt** CUDA 12.4 wheel instead of this source build:

`dependency_programe/wheels_gpu_win/llama_cpp_python-0.3.25-py3-none-win_amd64.whl`

That wheel still needs an NVIDIA driver that supports CUDA 12.4. It is not produced by `CMAKE_ARGS`; it is already compiled.
