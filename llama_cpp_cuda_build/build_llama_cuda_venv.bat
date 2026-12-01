@echo off
REM Wrapper: compile llama-cpp-python 0.3.25 into a CUDA venv (PowerShell script).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_llama_cuda_venv.ps1"
pause
