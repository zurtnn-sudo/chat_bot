"""FastAPI sidecar entry point.

On startup it loads config, opens the DB (migrate), loads safety rules + prompts,
and instantiates the configured model connector. Multi-user: data routes require
a bearer token (from /auth/login); public routes are /health, /runtime, /auth/*.
Run standalone:  python -m app.main --port 8765
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Optional

import uvicorn
from fastapi import Depends, FastAPI, File, Header, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from .config import Config, load_config
from .core.schemas import (AuthRequest, AuthResponse, ChatRequest, ChatResponse, PasswordReset,
                           SettingsModel, TTSRequest)
from .core.tutor_engine import TutorEngine
from .db.database import Database
from .db.repositories import Repositories
from .middleware import GuardMiddleware
from .model.factory import build_connector, build_stt_connector, build_tts_connector
from .prompts.prompt_manager import PromptManager
from .safety.loader import load_safety_rules


def build_app(config: Config) -> FastAPI:
    """Construct and wire the FastAPI app: middleware, auth deps, and all routes.

    Everything is built off the passed Config so the app and eval harness share
    one construction path."""
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """Startup/shutdown: open the DB, load rules/prompts, build connectors and
        the engine onto app.state, warm the model, then dispose the DB on exit."""
        db = Database(config.database_url)
        repos = Repositories(db)
        rules = load_safety_rules(config.content_dir)
        prompts = PromptManager(config.content_dir)
        model = build_connector(config)

        app.state.config = config
        app.state.db = db
        app.state.repos = repos
        app.state.prompts = prompts
        app.state.engine = TutorEngine(config, rules, prompts, model, repos)
        app.state.model = model
        # Voice connectors load their models lazily on first use, so startup stays
        # fast and a server without the voice models still boots normally.
        app.state.stt = build_stt_connector(config)
        app.state.tts = build_tts_connector(config)

        # Warm the model so the first chat isn't slow and /runtime is accurate.
        try:
            await model.check_model_available()
        except Exception:
            pass
        try:
            yield
        finally:
            db.close()

    app = FastAPI(title="English Tutor Backend", version="0.2.0", lifespan=lifespan)
    app.add_middleware(
        GuardMiddleware,
        max_bytes=config.max_request_bytes,
        max_audio_bytes=config.max_audio_bytes,
        gen_limit=config.rate_limit_per_min,
        auth_limit=config.auth_rate_limit_per_min,
    )
    # CORS (added last -> outermost) so the Electron renderer (file:// origin) and
    # any browser client can call the API. Auth is via the Authorization header,
    # not cookies, so wildcard origins are safe here (no credentials).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False,
    )

    # ---- auth dependencies ----
    async def current_user_id(authorization: Optional[str] = Header(default=None)) -> int:
        """Resolve the bearer token to a user id; 401 if missing/invalid. Used as a
        dependency to gate all per-user routes."""
        token = ""
        if authorization and authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        uid = app.state.repos.user_id_for_token(token)
        if uid is None:
            raise HTTPException(status_code=401, detail="invalid or missing token")
        return uid

    async def current_admin_id(user_id: int = Depends(current_user_id)) -> int:
        """Like current_user_id but also requires the admin (teacher) role; 403 otherwise."""
        user = app.state.repos.get_user(user_id)
        if not user or user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="admin only")
        return user_id

    # ---- public ----
    @app.get("/health")
    async def health():
        """Liveness probe (public, rate-limit exempt) — the desktop app polls it."""
        return {"status": "ok"}

    @app.get("/runtime")
    async def runtime():
        """Report model + voice runtime status so the client can show readiness and
        show/hide the mic and speaker controls."""
        status = await app.state.model.get_runtime_status()
        data = status.__dict__
        # Report voice availability too so the client can show/hide mic + speaker.
        data["stt"] = await app.state.stt.status()
        data["tts"] = await app.state.tts.status()
        return data

    @app.post("/auth/register", response_model=AuthResponse)
    async def register(req: AuthRequest):
        """Create a new account and return a fresh bearer token (the first account
        registered becomes the admin/teacher)."""
        try:
            uid = app.state.repos.register_user(req.username, req.password)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        token = app.state.repos.create_token(uid)
        user = app.state.repos.get_user(uid) or {}
        return AuthResponse(token=token, user_id=uid, display_name=user.get("display_name"),
                            role=user.get("role", "learner"))

    @app.post("/auth/login", response_model=AuthResponse)
    async def login(req: AuthRequest):
        """Verify credentials and issue a new bearer token; 401 on bad login."""
        uid = app.state.repos.authenticate(req.username, req.password)
        if uid is None:
            raise HTTPException(status_code=401, detail="invalid username or password")
        token = app.state.repos.create_token(uid)
        user = app.state.repos.get_user(uid) or {}
        return AuthResponse(token=token, user_id=uid, display_name=user.get("display_name"),
                            role=user.get("role", "learner"))

    # ---- admin (teacher) account management ----
    @app.get("/admin/users")
    async def admin_list_users(_admin: int = Depends(current_admin_id)):
        """Admin only: list all accounts."""
        return app.state.repos.list_users()

    @app.post("/admin/users/{target_id}/password")
    async def admin_reset_password(target_id: int, req: PasswordReset, _admin: int = Depends(current_admin_id)):
        """Admin only: reset another user's password (the teacher's recovery path)."""
        if not app.state.repos.set_password(target_id, req.new_password):
            raise HTTPException(status_code=404, detail="user not found")
        return {"status": "ok"}

    @app.delete("/admin/users/{target_id}")
    async def admin_delete_user(target_id: int, admin_id: int = Depends(current_admin_id)):
        """Admin only: delete a user (refuses to delete the caller's own admin account)."""
        if target_id == admin_id:
            raise HTTPException(status_code=400, detail="cannot delete your own admin account")
        if not app.state.repos.delete_user(target_id):
            raise HTTPException(status_code=404, detail="user not found")
        return {"status": "ok"}

    # ---- authenticated (per-user) ----
    @app.post("/chat", response_model=ChatResponse)
    async def chat(req: ChatRequest, user_id: int = Depends(current_user_id)):
        """Single-shot tutor turn: run the request through the engine and return the
        full response (safety + correction applied)."""
        return await app.state.engine.handle_chat(req, user_id)

    @app.post("/chat/stream")
    async def chat_stream(req: ChatRequest, user_id: int = Depends(current_user_id)):
        """Streaming tutor turn as Server-Sent Events (one JSON object per SSE
        `data:` line) for live token-by-token UI."""
        async def event_source():
            """Adapt the engine's async event stream into SSE-framed lines."""
            async for event in app.state.engine.handle_chat_stream(req, user_id):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            event_source(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/settings", response_model=SettingsModel)
    async def get_settings(user_id: int = Depends(current_user_id)):
        """Return the caller's tutor settings (level, mode, strictness, ...)."""
        return SettingsModel(**app.state.repos.get_settings(user_id))

    @app.put("/settings", response_model=SettingsModel)
    async def put_settings(settings: SettingsModel, user_id: int = Depends(current_user_id)):
        """Update the caller's settings and return the merged result."""
        return SettingsModel(**app.state.repos.update_settings(user_id, settings.model_dump()))

    @app.get("/stats")
    async def stats(user_id: int = Depends(current_user_id)):
        """Return the caller's progress stats (XP, streak, counts, due reviews)."""
        return app.state.repos.get_stats(user_id)

    @app.get("/mistakes")
    async def mistakes(limit: int = 50, user_id: int = Depends(current_user_id)):
        """List the caller's recorded grammar mistakes, newest first."""
        return app.state.repos.list_mistakes(user_id, limit)

    @app.get("/vocabulary")
    async def vocabulary(limit: int = 100, user_id: int = Depends(current_user_id)):
        """List the caller's saved vocabulary items, newest first."""
        return app.state.repos.list_vocabulary(user_id, limit)

    @app.get("/lessons")
    async def lessons(_user_id: int = Depends(current_user_id)):
        """Return the catalogue of structured lessons (auth required, not per-user)."""
        return app.state.prompts.get_lessons()

    # ---- voice (speech-to-text / text-to-speech) ----
    @app.post("/stt")
    async def speech_to_text(file: UploadFile = File(...), _user_id: int = Depends(current_user_id)):
        """Transcribe an uploaded audio clip to English text; 503 if STT is off,
        400 on empty upload, 500 if transcription fails."""
        if not await app.state.stt.available():
            raise HTTPException(status_code=503, detail="speech-to-text not available")
        audio = await file.read()
        if not audio:
            raise HTTPException(status_code=400, detail="empty audio upload")
        try:
            text = await app.state.stt.transcribe(audio)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"transcription failed: {e}")
        return {"text": text}

    @app.post("/tts")
    async def text_to_speech(req: TTSRequest, _user_id: int = Depends(current_user_id)):
        """Synthesize text to a WAV audio response; 503 if TTS is off, 500 on failure."""
        if not await app.state.tts.available():
            raise HTTPException(status_code=503, detail="text-to-speech not available")
        try:
            wav = await app.state.tts.synthesize(req.text)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"synthesis failed: {e}")
        return Response(content=wav, media_type="audio/wav",
                        headers={"Cache-Control": "no-store"})

    @app.post("/shutdown")
    async def shutdown():
        """Ask the server to stop (the desktop app calls this on quit). Schedules a
        SIGTERM shortly after replying so the response is sent first."""
        import os
        import signal
        import threading

        def _stop():
            """Send SIGTERM to this process to trigger a clean uvicorn shutdown."""
            os.kill(os.getpid(), signal.SIGTERM)

        threading.Timer(0.2, _stop).start()
        return {"status": "stopping"}

    return app


def main() -> None:
    """Load config, build the app, and run it under uvicorn (standalone entry point)."""
    config = load_config()
    app = build_app(config)
    uvicorn.run(app, host=config.host, port=config.port, log_level="info")


if __name__ == "__main__":
    main()
