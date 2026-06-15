dependency_programe/  -  Offline installers and Python wheels for the English Tutor
========================================================================================

Everything needed to install and run this project on a Windows 11 machine that has
NO internet connection. Nothing here is downloaded at runtime.

Contents
--------
python\
    python-3.10.11-amd64.exe      Official Python 3.10.11 (64-bit) installer.
                                  The project REQUIRES Python 3.10 (not 3.11/3.12/3.13).

node\
    node-v24.13.0-x64.msi         Node.js installer. Only needed to run/rebuild the
                                  desktop client (the electron\ folder). The backend
                                  server does NOT need Node.

wheels\
    56 .whl files                 Every Python package the backend needs, pre-built for
                                  Python 3.10 / Windows 64-bit. This includes the LLM runtime
                                  and the voice libraries (faster-whisper, ctranslate2, av,
                                  onnxruntime, tokenizers, huggingface-hub, piper-tts,
                                  python-multipart) and their dependencies.

                                    llama_cpp_python-0.3.25-...-win_amd64.whl
                                  *** This llama-cpp-python wheel is a CUSTOM AVX2 build. ***
                                  It runs on CPUs that lack AVX512 (e.g. Intel i7-12700).
                                  Do NOT replace it with a wheel from the internet - the
                                  generic build uses AVX512 and crashes on load (0xc000001d).
                                  (The voice wheels are stock PyPI wheels — they use runtime
                                  CPU dispatch, so they do NOT need a custom AVX2 build.)

                                  Voice MODEL files are NOT here — they live under models\:
                                    models\whisper\medium.en\   (speech-to-text, ~1.5 GB)
                                    models\piper\*.onnx          (text-to-speech voice)

How it is used
--------------
The setup_offline.bat script in the CHAT_BOT root installs Python (if missing) and then:

    pip install --no-index --find-links dependency_programe\wheels -r backend\requirements.txt

--no-index means pip never touches the internet; it installs only from wheels\ above.

See ..\DEPLOY_OFFLINE.md for the full step-by-step deployment guide.
