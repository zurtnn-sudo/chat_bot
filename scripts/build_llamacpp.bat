@echo off
REM Build llama-cpp-python from source for a CPU WITHOUT AVX512 (e.g. Intel 12th gen).
REM Enables AVX2/FMA/F16C/AVX, disables AVX512. Uses a short TMP to dodge long paths.

call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if errorlevel 1 (echo vcvars64 failed & exit /b 1)

set "CMAKE_ARGS=-DGGML_NATIVE=OFF -DGGML_AVX512=OFF -DGGML_AVX2=ON -DGGML_AVX=ON -DGGML_FMA=ON -DGGML_F16C=ON"
set "FORCE_CMAKE=1"
set "TMP=C:\b"
set "TEMP=C:\b"
set "PY=F:\personal task\chat_bot\backend\.venv\Scripts\python.exe"

echo === uninstalling existing llama-cpp-python ===
"%PY%" -m pip uninstall -y llama-cpp-python

echo === building llama-cpp-python from source (AVX2, no AVX512) ===
"%PY%" -m pip install llama-cpp-python --no-binary=llama-cpp-python --no-cache-dir
exit /b %errorlevel%
