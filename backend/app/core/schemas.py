"""Pydantic request/response models — the contract between Electron and the sidecar."""
from __future__ import annotations

from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field

Mode = Literal["grammar", "free", "vocab", "tech"]
BlockReason = Literal[
    "non_english", "restricted_topic", "non_educational", "output_filtered", "model_unavailable"
]


class ChatRequest(BaseModel):
    """A single chat turn from the UI: the learning mode, the learner's text, and
    the session to continue (None starts a new one)."""
    mode: Mode = "grammar"
    text: str = Field(min_length=1, max_length=4000)
    session_id: Optional[int] = None


class GrammarResult(BaseModel):
    """The structured fields a grammar-correction turn produces."""
    corrected_sentence: str
    more_natural_sentence: str
    explanation: str
    practice_sentence: str
    mistake_type: str


class TTSRequest(BaseModel):
    """Text-to-speech request: the text to synthesize into audio."""
    text: str = Field(min_length=1, max_length=2000)


class ChatResponse(BaseModel):
    """A completed chat turn returned to the UI: display + speech text, the
    structured result (None when blocked), and any block reason."""
    session_id: int
    mode: Mode
    blocked: bool = False
    block_reason: Optional[BlockReason] = None
    # Human-readable text the UI shows directly (rendered from `result` or a template).
    display_text: str
    # Plain spoken-friendly text for TTS (the natural part, no field labels).
    speech_text: str = ""
    # Structured field values for modes that have them. None when blocked.
    result: Optional[Dict[str, Any]] = None


class AuthRequest(BaseModel):
    """Login/registration credentials submitted to the /auth routes."""
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)


class AuthResponse(BaseModel):
    """Successful-auth payload: the bearer token plus the user's identity/role."""
    token: str
    user_id: int
    display_name: Optional[str] = None
    role: str = "learner"


class PasswordReset(BaseModel):
    """Body for setting a new password (admin reset / self-service change)."""
    new_password: str = Field(min_length=1, max_length=200)


class SettingsModel(BaseModel):
    """Per-learner preferences that shape every turn: CEFR level, default mode,
    correction strictness, response length, and what to persist."""
    english_level: Literal["A1", "A2", "B1", "B2"] = "A2"
    learning_mode: Mode = "grammar"
    correction_strictness: Literal["gentle", "normal", "strict"] = "normal"
    response_length: Literal["short", "normal", "detailed"] = "normal"
    save_history: bool = True
    save_mistakes: bool = True
