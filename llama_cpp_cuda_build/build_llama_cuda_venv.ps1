# Creates a venv that contains ONLY llama-cpp-python==0.3.25
# compiled from source with:
#   $env:CMAKE_ARGS = "-DGGML_CUDA=on"
#   $env:FORCE_CMAKE = "1"
#
# Run this ON the Windows GPU PC (PowerShell). This Linux/dev machine cannot
# compile a Windows CUDA binary.
#
# Prerequisites on that PC:
#   - Python 3.10 64-bit
#   - Visual Studio 2022 Build Tools (Desktop development with C++)
#   - NVIDIA CUDA Toolkit (nvcc on PATH, or CUDA_PATH set)
#
# Usage (from this folder):
#   powershell -ExecutionPolicy Bypass -File .\build_llama_cuda_venv.ps1

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Src = Join-Path $Root "llama_cpp_python-0.3.25.tar.gz"
$Deps = Join-Path $Root "build_deps"
$Venv = Join-Path $Root ".venv"
$Py = Join-Path $Venv "Scripts\python.exe"

if (-not (Test-Path $Src)) {
    throw "Missing source archive: $Src"
}
if (-not (Test-Path $Deps)) {
    throw "Missing build_deps folder: $Deps"
}

Write-Host "=== Locate Python 3.10 ==="
$PyLauncher = $null
try {
    $ver = & py -3.10 -c "import sys; print(sys.version)" 2>$null
    if ($LASTEXITCODE -eq 0) { $PyLauncher = "py -3.10" }
} catch {}
if (-not $PyLauncher) {
    $sysver = & python -c "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}')" 2>$null
    if ($sysver -eq "3.10") { $PyLauncher = "python" }
}
if (-not $PyLauncher) {
    throw "Python 3.10 not found. Install 64-bit Python 3.10 and retry."
}
Write-Host "Using $PyLauncher  ($ver)"

Write-Host "=== Check CUDA compiler (nvcc) ==="
$nvcc = Get-Command nvcc -ErrorAction SilentlyContinue
if (-not $nvcc) {
    if ($env:CUDA_PATH) {
        $candidate = Join-Path $env:CUDA_PATH "bin\nvcc.exe"
        if (Test-Path $candidate) { $nvcc = $candidate }
    }
}
if (-not $nvcc) {
    throw "nvcc not found. Install NVIDIA CUDA Toolkit and reopen PowerShell so PATH includes CUDA\bin."
}
Write-Host "nvcc: $nvcc"
& nvcc --version

Write-Host "=== Create venv at $Venv ==="
if (Test-Path $Venv) {
    Write-Host "Removing existing .venv so this is a clean CUDA source build..."
    Remove-Item -Recurse -Force $Venv
}
if ($PyLauncher -eq "py -3.10") {
    & py -3.10 -m venv $Venv
} else {
    & python -m venv $Venv
}
if (-not (Test-Path $Py)) { throw "Failed to create venv." }

Write-Host "=== Install build tools + runtime deps from local wheels (offline) ==="
& $Py -m pip install --upgrade pip --no-index --find-links $Deps --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed" }
& $Py -m pip install --no-index --find-links $Deps --disable-pip-version-check `
    cmake ninja scikit-build-core numpy diskcache jinja2 typing-extensions setuptools wheel
if ($LASTEXITCODE -ne 0) { throw "build-dep install failed" }

Write-Host "=== Compile llama-cpp-python==0.3.25 from source with GGML_CUDA=on ==="
$env:CMAKE_ARGS = "-DGGML_CUDA=on"
$env:FORCE_CMAKE = "1"
# Isolated builds would try to download scikit-build-core/cmake from the internet.
$env:PIP_NO_INDEX = "1"
Write-Host "CMAKE_ARGS=$env:CMAKE_ARGS"
Write-Host "FORCE_CMAKE=$env:FORCE_CMAKE"

& $Py -m pip install `
    --no-build-isolation `
    --no-index `
    --find-links $Deps `
    --no-cache-dir `
    --force-reinstall `
    --no-binary llama-cpp-python `
    --disable-pip-version-check `
    $Src
if ($LASTEXITCODE -ne 0) {
    throw "CUDA source build FAILED. Need VS 2022 C++ Build Tools + CUDA Toolkit. A CPU .whl was NOT used."
}

Write-Host "=== Verify GPU offload ==="
& $Py -c "from llama_cpp import llama_cpp; ok=bool(llama_cpp.llama_supports_gpu_offload()); print('GPU offload supported:', ok); raise SystemExit(0 if ok else 1)"
if ($LASTEXITCODE -ne 0) {
    throw "Build finished but llama_supports_gpu_offload() is False. CUDA did not link. Check nvcc and CMAKE_ARGS."
}

Write-Host ""
Write-Host "Done. Venv with ONLY llama-cpp-python 0.3.25 (CUDA) is at:"
Write-Host "  $Venv"
Write-Host "Activate:  $Venv\Scripts\Activate.ps1"
