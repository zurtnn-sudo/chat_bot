@echo off
REM Build a redistributable llama-cpp-python WHEEL for a CPU WITHOUT AVX512
REM (e.g. Intel 12th gen). Output goes to dependency_programe/wheels so the
REM offline target can pip-install it with no compiler.

call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if errorlevel 1 (echo vcvars64 failed & exit /b 1)

set "CMAKE_ARGS=-DGGML_NATIVE=OFF -DGGML_AVX512=OFF -DGGML_AVX2=ON -DGGML_AVX=ON -DGGML_FMA=ON -DGGML_F16C=ON"
set "FORCE_CMAKE=1"
if not exist C:\b mkdir C:\b
set "TMP=C:\b"
set "TEMP=C:\b"
set "PY=F:\personal task\chat_bot\backend\.venv\Scripts\python.exe"
set "OUT=F:\personal task\chat_bot\dependency_programe\wheels"

echo === building llama-cpp-python==0.3.25 AVX2 wheel -> %OUT% ===
"%PY%" -m pip wheel llama-cpp-python==0.3.25 --no-binary=llama-cpp-python --no-deps --no-cache-dir -w "%OUT%"
exit /b %errorlevel%
