"""Database layer (SQLAlchemy Core) — portable across SQLite and MySQL.

The backend is chosen by URL:
  - sqlite:///<path>            local dev / eval (no server)
  - mysql+pymysql://u:p@host/db LAN server

Table definitions live here, so `metadata.create_all()` emits the correct DDL
for whichever dialect is in use. All dialect-specific behaviour (dates, upserts)
is handled in Python in repositories.py, so no raw per-dialect SQL is needed.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import (
    Column, DateTime, Date, Float, ForeignKey, Integer, MetaData, String,
    Table, Text, UniqueConstraint, create_engine, event,
)
from sqlalchemy.engine import URL

DEFAULT_SETTINGS = {
    "english_level": "A2",
    "learning_mode": "grammar",
    "correction_strictness": "normal",
    "response_length": "normal",
    "save_history": True,
    "save_mistakes": True,
}


def utc_now() -> datetime:
    """Naive UTC timestamp for DB storage (consistent across dialects)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def utc_date():
    """Today's date in UTC (for review-scheduling Date columns)."""
    return datetime.now(timezone.utc).date()


metadata = MetaData()

# --- accounts (Phase 2: multi-user) ---
users = Table(
    "users", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("username", String(64), nullable=False, unique=True),
    Column("password_hash", String(255), nullable=False),
    Column("password_salt", String(64), nullable=False),
    Column("display_name", String(191)),
    Column("role", String(16), nullable=False, default="learner"),  # "admin" | "learner"
    Column("created_at", DateTime, nullable=False),
)

auth_tokens = Table(
    "auth_tokens", metadata,
    Column("token", String(64), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("created_at", DateTime, nullable=False),
    Column("expires_at", DateTime, nullable=False),
)

_USER_FK = lambda: ForeignKey("users.id", ondelete="CASCADE")  # noqa: E731

sessions = Table(
    "sessions", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, _USER_FK(), nullable=False, index=True),
    Column("mode", String(32), nullable=False),
    Column("started_at", DateTime, nullable=False),
    Column("ended_at", DateTime),
    Column("message_count", Integer, nullable=False, default=0),
)

messages = Table(
    "messages", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, _USER_FK(), nullable=False, index=True),
    Column("session_id", Integer, ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("role", String(16), nullable=False),
    Column("content", Text, nullable=False),
    Column("was_blocked", Integer, nullable=False, default=0),
    Column("created_at", DateTime, nullable=False),
)

mistakes = Table(
    "mistakes", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, _USER_FK(), nullable=False, index=True),
    Column("session_id", Integer, ForeignKey("sessions.id", ondelete="SET NULL")),
    Column("original_sentence", Text, nullable=False),
    Column("corrected_sentence", Text, nullable=False),
    Column("natural_sentence", Text),
    Column("mistake_type", String(32)),
    Column("explanation", Text),
    Column("student_level", String(8), nullable=False),
    Column("created_at", DateTime, nullable=False),
    Column("review_count", Integer, nullable=False, default=0),
    Column("next_review_date", Date, index=True),
    Column("mastery_score", Float, nullable=False, default=0.0),
)

vocabulary_items = Table(
    "vocabulary_items", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, _USER_FK(), nullable=False, index=True),
    Column("word", String(191), nullable=False),
    Column("definition", Text),
    Column("example", Text),
    Column("level", String(8), nullable=False),
    Column("source", String(32)),
    Column("created_at", DateTime, nullable=False),
    Column("review_count", Integer, nullable=False, default=0),
    Column("next_review_date", Date),
    Column("mastery_score", Float, nullable=False, default=0.0),
    UniqueConstraint("user_id", "word", "level", name="uq_vocab_user_word_level"),
)

review_items = Table(
    "review_items", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, _USER_FK(), nullable=False, index=True),
    Column("item_type", String(16), nullable=False),
    Column("ref_id", Integer, nullable=False),
    Column("next_review_date", Date, nullable=False, index=True),
    Column("interval_days", Integer, nullable=False, default=1),
    Column("ease", Float, nullable=False, default=2.5),
    Column("last_reviewed", DateTime),
)

lesson_progress = Table(
    "lesson_progress", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, _USER_FK(), nullable=False, index=True),
    Column("lesson_key", String(191), nullable=False),
    Column("status", String(16), nullable=False, default="not_started"),
    Column("score", Float),
    Column("updated_at", DateTime, nullable=False),
    UniqueConstraint("user_id", "lesson_key", name="uq_lesson_user_key"),
)

blocked_requests = Table(
    "blocked_requests", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, _USER_FK(), nullable=False, index=True),
    Column("raw_text", Text, nullable=False),
    Column("block_reason", String(32), nullable=False),
    Column("matched_rule", String(191)),
    Column("created_at", DateTime, nullable=False),
)

# Per-user settings: composite PK (user_id, key).
settings = Table(
    "settings", metadata,
    Column("user_id", Integer, _USER_FK(), primary_key=True),
    Column("key", String(191), primary_key=True),
    Column("value", Text, nullable=False),
)


class Database:
    """Owns the SQLAlchemy engine and runs the lightweight schema migration.

    Picks SQLite (file, with WAL + FK pragmas) or a pooled server engine based on
    the URL scheme, then ensures the schema is up to date."""

    def __init__(self, url: str):
        """Create the engine for `url` (SQLite vs. server dialect) and migrate."""
        self.url = url
        if url.startswith("sqlite"):
            db_file = url.split("sqlite:///", 1)[1] if ":///" in url else ""
            if db_file:
                Path(db_file).parent.mkdir(parents=True, exist_ok=True)
            self.engine = create_engine(
                URL.create("sqlite", database=db_file),
                connect_args={"check_same_thread": False},
                future=True,
            )

            @event.listens_for(self.engine, "connect")
            def _sqlite_pragmas(dbapi_conn, _record):  # noqa: ANN001
                """Enforce foreign keys and enable WAL on every new SQLite connection
                (both are per-connection settings, off by default)."""
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA foreign_keys=ON")
                cur.execute("PRAGMA journal_mode=WAL")
                cur.close()
        else:
            # MySQL / MariaDB (and any other server dialect): pooled engine.
            self.engine = create_engine(
                url, future=True, pool_pre_ping=True, pool_recycle=3600, pool_size=10, max_overflow=20
            )
        self._migrate()

    def _migrate(self) -> None:
        """Bring the schema up to date: create missing tables, then add new columns."""
        # Create any missing tables, then add any missing COLUMNS to existing
        # tables. This lightweight additive migration covers the common case of
        # schema evolution (new columns) without a full migration tool. It does
        # NOT handle renames/drops/type changes — those need a real migration.
        metadata.create_all(self.engine, checkfirst=True)
        self._add_missing_columns()

    def _add_missing_columns(self) -> None:
        """For each existing table, ALTER in any column defined in metadata but not
        yet present (with its scalar default), so new fields appear on old DBs."""
        from sqlalchemy import inspect as sa_inspect, text

        insp = sa_inspect(self.engine)
        dialect = self.engine.dialect
        prep = dialect.identifier_preparer
        for table in metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in existing:
                    continue
                coltype = col.type.compile(dialect=dialect)
                ddl = f"ALTER TABLE {prep.format_table(table)} ADD COLUMN {prep.quote(col.name)} {coltype}"
                default = col.default
                if default is not None and getattr(default, "is_scalar", False):
                    val = default.arg
                    if isinstance(val, bool):
                        lit = "1" if val else "0"
                    elif isinstance(val, str):
                        lit = "'" + val.replace("'", "''") + "'"
                    else:
                        lit = str(val)
                    ddl += f" DEFAULT {lit}"
                    if not col.nullable:
                        ddl += " NOT NULL"
                with self.engine.begin() as conn:
                    conn.execute(text(ddl))

    def close(self) -> None:
        """Dispose the engine and its connection pool (called on app shutdown)."""
        self.engine.dispose()
