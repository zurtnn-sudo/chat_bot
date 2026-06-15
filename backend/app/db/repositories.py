"""Data-access helpers (SQLAlchemy Core), multi-user. Every data method is
scoped by user_id; auth/user management lives here too. Works on SQLite + MySQL."""
from __future__ import annotations

import json
from datetime import timedelta
from typing import Optional

from sqlalchemy import and_, func, select

from ..security import hash_password, new_token, verify_password
from .database import (
    Database, DEFAULT_SETTINGS, auth_tokens, blocked_requests, messages, mistakes,
    sessions, settings, users, utc_date, utc_now, vocabulary_items,
)

TOKEN_TTL_HOURS = 24 * 30  # 30 days


class Repositories:
    """All data access for the app — one method per operation, every data query
    scoped by user_id. Holds the shared engine; opens a connection per call."""

    def __init__(self, db: Database):
        self.db = db
        self.engine = db.engine

    # ==== accounts / auth ===============================================
    def register_user(self, username: str, password: str, display_name: Optional[str] = None) -> int:
        """Create a user (first one becomes admin) with hashed password and default
        settings; returns the new user id. Raises ValueError on bad/duplicate input."""
        username = username.strip()
        if not username or not password:
            raise ValueError("username and password are required")
        pw_hash, salt = hash_password(password)
        with self.engine.begin() as conn:
            if conn.execute(select(users.c.id).where(users.c.username == username)).first():
                raise ValueError("username already taken")
            # The very first account becomes the admin (the teacher); the rest are learners.
            count = conn.execute(select(func.count()).select_from(users)).scalar() or 0
            role = "admin" if count == 0 else "learner"
            res = conn.execute(users.insert().values(
                username=username, password_hash=pw_hash, password_salt=salt,
                display_name=display_name or username, role=role, created_at=utc_now(),
            ))
            user_id = int(res.inserted_primary_key[0])
            for key, value in DEFAULT_SETTINGS.items():
                conn.execute(settings.insert().values(user_id=user_id, key=key, value=json.dumps(value)))
        return user_id

    def authenticate(self, username: str, password: str) -> Optional[int]:
        """Return the user id if username + password verify, else None."""
        with self.engine.connect() as conn:
            row = conn.execute(
                select(users.c.id, users.c.password_hash, users.c.password_salt)
                .where(users.c.username == username.strip())
            ).first()
        if row and verify_password(password, row.password_hash, row.password_salt):
            return int(row.id)
        return None

    def get_user(self, user_id: int) -> Optional[dict]:
        """Return public profile fields (id, username, display_name, role) or None."""
        with self.engine.connect() as conn:
            row = conn.execute(
                select(users.c.id, users.c.username, users.c.display_name, users.c.role)
                .where(users.c.id == user_id)
            ).mappings().first()
        return dict(row) if row else None

    # ---- admin (teacher) account management ----
    def list_users(self) -> list:
        """Return all users (id, username, display_name, role, created_at) by id."""
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(users.c.id, users.c.username, users.c.display_name, users.c.role, users.c.created_at)
                .order_by(users.c.id.asc())
            ).mappings().all()
        return [dict(r) for r in rows]

    def set_password(self, user_id: int, new_password: str) -> bool:
        """Re-hash and store a new password; return False if the user doesn't exist."""
        if not new_password:
            raise ValueError("password is required")
        pw_hash, salt = hash_password(new_password)
        with self.engine.begin() as conn:
            res = conn.execute(users.update().where(users.c.id == user_id)
                               .values(password_hash=pw_hash, password_salt=salt))
            return res.rowcount > 0

    def delete_user(self, user_id: int) -> bool:
        """Delete a user (cascades to their data); return False if not found."""
        with self.engine.begin() as conn:
            res = conn.execute(users.delete().where(users.c.id == user_id))
            return res.rowcount > 0

    def create_token(self, user_id: int, ttl_hours: int = TOKEN_TTL_HOURS) -> str:
        """Issue and store a new bearer token for the user; return it."""
        token = new_token()
        now = utc_now()
        with self.engine.begin() as conn:
            conn.execute(auth_tokens.insert().values(
                token=token, user_id=user_id, created_at=now, expires_at=now + timedelta(hours=ttl_hours),
            ))
        return token

    def user_id_for_token(self, token: str) -> Optional[int]:
        """Return the user id for a non-expired token, else None."""
        if not token:
            return None
        with self.engine.connect() as conn:
            row = conn.execute(
                select(auth_tokens.c.user_id, auth_tokens.c.expires_at).where(auth_tokens.c.token == token)
            ).first()
        if row and row.expires_at > utc_now():
            return int(row.user_id)
        return None

    def delete_token(self, token: str) -> None:
        """Revoke a token (logout)."""
        with self.engine.begin() as conn:
            conn.execute(auth_tokens.delete().where(auth_tokens.c.token == token))

    # ==== sessions ======================================================
    def create_session(self, user_id: int, mode: str) -> int:
        """Start a new chat session for the user and return its id."""
        with self.engine.begin() as conn:
            res = conn.execute(sessions.insert().values(
                user_id=user_id, mode=mode, started_at=utc_now(), message_count=0))
            return int(res.inserted_primary_key[0])

    def ensure_session(self, user_id: int, session_id: Optional[int], mode: str) -> int:
        """Return session_id if it exists and belongs to the user, else create a new
        session (prevents reusing or hijacking another user's session)."""
        if session_id is not None:
            with self.engine.connect() as conn:
                owned = conn.execute(select(sessions.c.id).where(
                    and_(sessions.c.id == session_id, sessions.c.user_id == user_id))).first()
            if owned:
                return session_id
        return self.create_session(user_id, mode)

    # ==== messages ======================================================
    def add_message(self, user_id: int, session_id: int, role: str, content: str, was_blocked: bool = False) -> None:
        """Append a message to a session and bump the session's message_count."""
        with self.engine.begin() as conn:
            conn.execute(messages.insert().values(
                user_id=user_id, session_id=session_id, role=role, content=content,
                was_blocked=1 if was_blocked else 0, created_at=utc_now()))
            conn.execute(sessions.update().where(sessions.c.id == session_id)
                         .values(message_count=sessions.c.message_count + 1))

    def get_recent_messages(self, user_id: int, session_id: int, limit: int = 4) -> list:
        """Return the last `limit` non-blocked messages in chronological order (used
        as short conversation context for the model)."""
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(messages.c.role, messages.c.content).where(and_(
                    messages.c.session_id == session_id, messages.c.user_id == user_id, messages.c.was_blocked == 0))
                .order_by(messages.c.id.desc()).limit(limit)
            ).mappings().all()
        return list(reversed([dict(r) for r in rows]))

    # ==== mistakes ======================================================
    def add_mistake(self, user_id, session_id, original, corrected, natural, mistake_type, explanation, level) -> int:
        """Record a corrected grammar mistake, scheduled for review tomorrow; returns id."""
        with self.engine.begin() as conn:
            res = conn.execute(mistakes.insert().values(
                user_id=user_id, session_id=session_id, original_sentence=original, corrected_sentence=corrected,
                natural_sentence=natural, mistake_type=mistake_type, explanation=explanation,
                student_level=level, created_at=utc_now(), next_review_date=utc_date() + timedelta(days=1)))
            return int(res.inserted_primary_key[0])

    def get_recent_mistakes(self, user_id: int, limit: int = 3) -> list:
        """Mistakes due for review (earliest next_review_date first), for Mistake Review."""
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(mistakes).where(mistakes.c.user_id == user_id).order_by(
                    mistakes.c.next_review_date.is_(None),
                    mistakes.c.next_review_date.asc(),
                    mistakes.c.created_at.desc(),
                ).limit(limit)
            ).mappings().all()
        return [dict(r) for r in rows]

    def mark_mistake_reviewed(self, user_id: int, mistake_id: int) -> None:
        """Record a review: bump count + mastery and push next_review_date out (a
        simple spaced-repetition schedule that widens with each review)."""
        with self.engine.begin() as conn:
            row = conn.execute(select(mistakes.c.review_count, mistakes.c.mastery_score).where(
                and_(mistakes.c.id == mistake_id, mistakes.c.user_id == user_id))).first()
            if row is None:
                return
            new_count = (row.review_count or 0) + 1
            new_mastery = min(1.0, (row.mastery_score or 0.0) + 0.2)
            conn.execute(mistakes.update().where(
                and_(mistakes.c.id == mistake_id, mistakes.c.user_id == user_id)).values(
                review_count=new_count, mastery_score=new_mastery,
                next_review_date=utc_date() + timedelta(days=max(1, new_count * 2))))

    def list_mistakes(self, user_id: int, limit: int = 50) -> list:
        """List the user's mistakes, newest first (for the mistakes view)."""
        cols = [mistakes.c.id, mistakes.c.original_sentence, mistakes.c.corrected_sentence,
                mistakes.c.natural_sentence, mistakes.c.mistake_type, mistakes.c.explanation,
                mistakes.c.student_level, mistakes.c.created_at, mistakes.c.review_count,
                mistakes.c.next_review_date, mistakes.c.mastery_score]
        with self.engine.connect() as conn:
            rows = conn.execute(select(*cols).where(mistakes.c.user_id == user_id)
                                .order_by(mistakes.c.id.desc()).limit(limit)).mappings().all()
        return [dict(r) for r in rows]

    # ==== vocabulary ====================================================
    def add_vocabulary_item(self, user_id, word, definition, example, level, source="vocab") -> None:
        """Save a vocabulary word for the user (no-op if the same word+level exists),
        scheduled for review tomorrow."""
        with self.engine.begin() as conn:
            exists = conn.execute(select(vocabulary_items.c.id).where(and_(
                vocabulary_items.c.user_id == user_id, vocabulary_items.c.word == word,
                vocabulary_items.c.level == level))).first()
            if exists:
                return
            conn.execute(vocabulary_items.insert().values(
                user_id=user_id, word=word, definition=definition, example=example, level=level,
                source=source, created_at=utc_now(), next_review_date=utc_date() + timedelta(days=1)))

    def list_vocabulary(self, user_id: int, limit: int = 100) -> list:
        """List the user's saved vocabulary, newest first (for the vocabulary view)."""
        cols = [vocabulary_items.c.word, vocabulary_items.c.definition, vocabulary_items.c.example,
                vocabulary_items.c.level, vocabulary_items.c.created_at,
                vocabulary_items.c.review_count, vocabulary_items.c.mastery_score]
        with self.engine.connect() as conn:
            rows = conn.execute(select(*cols).where(vocabulary_items.c.user_id == user_id)
                                .order_by(vocabulary_items.c.id.desc()).limit(limit)).mappings().all()
        return [dict(r) for r in rows]

    def get_recent_vocabulary(self, user_id: int, limit: int = 3) -> list:
        """Words due for review (earliest next_review_date first), for Mistake Review."""
        cols = [vocabulary_items.c.id, vocabulary_items.c.word, vocabulary_items.c.definition,
                vocabulary_items.c.example]
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(*cols).where(vocabulary_items.c.user_id == user_id).order_by(
                    vocabulary_items.c.next_review_date.is_(None),
                    vocabulary_items.c.next_review_date.asc(),
                    vocabulary_items.c.id.desc(),
                ).limit(limit)
            ).mappings().all()
        return [dict(r) for r in rows]

    def mark_vocabulary_reviewed(self, user_id: int, vocab_id: int) -> None:
        """Record a review of a vocab item: bump count + mastery and reschedule (same
        widening spaced-repetition step as mistakes)."""
        with self.engine.begin() as conn:
            row = conn.execute(select(vocabulary_items.c.review_count, vocabulary_items.c.mastery_score)
                               .where(and_(vocabulary_items.c.id == vocab_id,
                                           vocabulary_items.c.user_id == user_id))).first()
            if row is None:
                return
            new_count = (row.review_count or 0) + 1
            new_mastery = min(1.0, (row.mastery_score or 0.0) + 0.2)
            conn.execute(vocabulary_items.update().where(and_(
                vocabulary_items.c.id == vocab_id, vocabulary_items.c.user_id == user_id)).values(
                review_count=new_count, mastery_score=new_mastery,
                next_review_date=utc_date() + timedelta(days=max(1, new_count * 2))))

    # ==== stats =========================================================
    def _streak_days(self, user_id: int) -> int:
        """Count consecutive days (ending today, or yesterday if today is idle) on
        which the user sent at least one message."""
        with self.engine.connect() as conn:
            rows = conn.execute(select(messages.c.created_at).where(
                and_(messages.c.user_id == user_id, messages.c.role == "user"))).all()
        active = {r[0].date().isoformat() for r in rows if r[0] is not None}
        if not active:
            return 0
        cur = utc_date()
        if cur.isoformat() not in active:
            cur = cur - timedelta(days=1)
            if cur.isoformat() not in active:
                return 0
        streak = 0
        while cur.isoformat() in active:
            streak += 1
            cur = cur - timedelta(days=1)
        return streak

    def get_stats(self, user_id: int) -> dict:
        """Aggregate the user's progress dashboard: counts, derived XP, due reviews,
        and current streak."""
        def count(stmt) -> int:
            """Run a scalar-count statement and return it as an int (0 if NULL)."""
            with self.engine.connect() as conn:
                return int(conn.execute(stmt).scalar() or 0)

        def n(table) -> int:
            """Count this user's rows in `table`."""
            return count(select(func.count()).select_from(table).where(table.c.user_id == user_id))

        n_mistakes = n(mistakes)
        words = n(vocabulary_items)
        n_sessions = n(sessions)
        n_messages = n(messages)
        reviews = count(select(func.coalesce(func.sum(mistakes.c.review_count), 0))
                        .where(mistakes.c.user_id == user_id))
        xp = words * 10 + n_mistakes * 10 + n_sessions * 5 + reviews * 5
        due = count(select(func.count()).select_from(mistakes).where(and_(
            mistakes.c.user_id == user_id, mistakes.c.next_review_date.is_not(None),
            mistakes.c.next_review_date <= utc_date())))
        return {
            "mistakes": n_mistakes,
            "words_learned": words,
            "sessions": n_sessions,
            "messages": n_messages,
            "blocked_requests": n(blocked_requests),
            "due_reviews": due,
            "xp": xp,
            "streak_days": self._streak_days(user_id),
        }

    # ==== blocked =======================================================
    def add_blocked(self, user_id: int, raw_text: str, reason: str, matched_rule: Optional[str]) -> None:
        """Log a blocked request (for stats and teacher review of what was refused)."""
        with self.engine.begin() as conn:
            conn.execute(blocked_requests.insert().values(
                user_id=user_id, raw_text=raw_text, block_reason=reason,
                matched_rule=matched_rule, created_at=utc_now()))

    # ==== settings (per-user) ===========================================
    def get_settings(self, user_id: int) -> dict:
        """Return the user's settings as a dict (values JSON-decoded from storage)."""
        with self.engine.connect() as conn:
            rows = conn.execute(select(settings.c.key, settings.c.value)
                                .where(settings.c.user_id == user_id)).all()
        return {k: json.loads(v) for k, v in rows}

    def update_settings(self, user_id: int, values: dict) -> dict:
        """Upsert the given setting keys (JSON-encoded) for the user; return the full
        updated settings dict."""
        with self.engine.begin() as conn:
            present = {r[0] for r in conn.execute(
                select(settings.c.key).where(settings.c.user_id == user_id)).all()}
            for key, value in values.items():
                jv = json.dumps(value)
                if key in present:
                    conn.execute(settings.update().where(and_(
                        settings.c.user_id == user_id, settings.c.key == key)).values(value=jv))
                else:
                    conn.execute(settings.insert().values(user_id=user_id, key=key, value=jv))
        return self.get_settings(user_id)
