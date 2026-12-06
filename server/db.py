from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker, Session

from server.settings import DATA_DIR, database_url, is_sqlite


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), default="")
    clerk_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    apple_sub: Mapped[str] = mapped_column(String(64), default="", index=True)
    apple_refresh_token: Mapped[str] = mapped_column(Text, default="")
    name: Mapped[str] = mapped_column(String(120), default="")
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    age: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gender: Mapped[str | None] = mapped_column(String(32), nullable=True)
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, default=False)
    plan: Mapped[str] = mapped_column(String(32), default="free")
    subscription_status: Mapped[str] = mapped_column(String(32), default="trialing")
    stripe_customer_id: Mapped[str] = mapped_column(String(64), default="")
    stripe_subscription_id: Mapped[str] = mapped_column(String(64), default="")
    recording_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stt_limit_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ResetToken(Base):
    __tablename__ = "reset_tokens"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EmailOtp(Base):
    __tablename__ = "email_otps"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), index=True)
    code_plain: Mapped[str] = mapped_column(String(6), default="")
    intent: Mapped[str] = mapped_column(String(16), default="login")
    name: Mapped[str] = mapped_column(String(120), default="")
    consent: Mapped[bool] = mapped_column(Boolean, default=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UsageSession(Base):
    __tablename__ = "usage_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    mode: Mapped[str] = mapped_column(String(32), default="interview")
    title: Mapped[str] = mapped_column(String(200), default="")
    title_source: Mapped[str] = mapped_column(String(16), default="preview")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stt_seconds: Mapped[float] = mapped_column(Float, default=0)
    llm_input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    llm_output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, default=0)
    audio_key: Mapped[str] = mapped_column(String(400), default="")
    notes_key: Mapped[str] = mapped_column(String(400), default="")
    kept: Mapped[bool] = mapped_column(Boolean, default=True)
    scene: Mapped[str] = mapped_column(String(32), default="")
    discarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class HistoryItem(Base):
    __tablename__ = "history_items"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("usage_sessions.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    qid: Mapped[str] = mapped_column(String(64), default="")
    text: Mapped[str] = mapped_column(Text, default="")
    speaker: Mapped[str] = mapped_column(String(64), default="")
    # #182: the sources a Think answer was based on (JSON), "" for every other row
    # and for records written before this shipped.
    sources: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ThinkSearchDay(Base):
    """#182: search attempts issued per fixed UTC day, project-wide.

    One row per day; the gate increments it with a guarded UPDATE, so concurrent
    workers cannot overshoot the daily cap and a restart cannot reset it.
    """

    __tablename__ = "think_search_days"

    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ThinkSearchState(Base):
    """#182: the trial-wide cumulative attempt counter (a single row: id='total').

    Deliberately NOT reset by month, deploy, New or restart: it is the application
    budget for the trial, not a billing-period counter.
    """

    __tablename__ = "think_search_state"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ThinkSearchRecord(Base):
    """#182: one row per search request id — the dedupe / snapshot record.

    Concurrency and duplicate submits of the SAME request reuse this instead of
    searching again; a user-initiated retry of the same question may create a new
    attempt (counted) with `parent_request_id` pointing at the previous one. Only a
    hash of the question is stored, never the question itself.
    """

    __tablename__ = "think_search_records"

    request_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True, default="")
    session_gen: Mapped[int] = mapped_column(Integer, default=0)
    question_hash: Mapped[str] = mapped_column(String(64), index=True, default="")
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    parent_request_id: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(16), default="")
    sources: Mapped[str] = mapped_column(Text, default="")
    retrieved_at: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UsageDay(Base):
    __tablename__ = "usage_days"
    __table_args__ = (UniqueConstraint("user_id", "day", name="uq_user_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    day: Mapped[str] = mapped_column(String(10), index=True)
    stt_seconds: Mapped[float] = mapped_column(Float, default=0)
    llm_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0)
    request_count: Mapped[int] = mapped_column(Integer, default=0)


class RecordingCharge(Base):
    """One row per native recording already charged against the daily quota.

    Keyed by (user_id, record_id) so a retried report never charges twice.
    """

    __tablename__ = "recording_charges"
    __table_args__ = (UniqueConstraint("user_id", "record_id", name="uq_user_record_charge"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    record_id: Mapped[str] = mapped_column(String(64))
    day: Mapped[str] = mapped_column(String(10))
    seconds: Mapped[float] = mapped_column(Float, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GlobalDay(Base):
    __tablename__ = "global_days"

    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    cost_usd: Mapped[float] = mapped_column(Float, default=0)
    stt_seconds: Mapped[float] = mapped_column(Float, default=0)
    llm_tokens: Mapped[int] = mapped_column(Integer, default=0)


class QuotaZone(Base):
    """The zone that anchors this account's quota day (P2-QUOTA-SERVER F1).

    The client declares its IANA zone on every ask, but one account must have one
    live quota day: without the anchor the same UTC day yields several full daily
    allowances by switching zones. `meter.resolve_quota_zone` owns every write.
    """

    __tablename__ = "quota_zones"

    user_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tz: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    plan: Mapped[str] = mapped_column(String(32), default="pro")
    amount_cents: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(8), default="usd")
    status: Mapped[str] = mapped_column(String(32), default="pending")
    stripe_checkout_id: Mapped[str] = mapped_column(String(80), default="")
    stripe_payment_intent: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class StripeEvent(Base):
    __tablename__ = "stripe_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Feedback(Base):
    __tablename__ = "feedback"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), default="")
    email: Mapped[str] = mapped_column(String(255), default="")
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), default="")
    action: Mapped[str] = mapped_column(String(64))
    detail: Mapped[str] = mapped_column(Text, default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


connect_args = {"check_same_thread": False, "timeout": 30} if is_sqlite() else {}
engine = create_engine(database_url(), connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

if is_sqlite():

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _record) -> None:  # noqa: ANN001
        # WAL lets readers run while a writer holds the file, and busy_timeout
        # makes concurrent writers wait instead of raising "database is locked".
        # Together they replace the process-wide lock this module used to hold.
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.close()


def _add_column_if_missing(table: str, column: str, spec: str) -> None:
    with engine.begin() as conn:
        if is_sqlite():
            rows = conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()
            names = {row[1] for row in rows}
            if column not in names:
                conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {spec}")
        else:
            conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {spec}")


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "backups").mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)
    _add_column_if_missing("history_items", "sources", "TEXT DEFAULT ''")
    _add_column_if_missing("users", "clerk_id", "VARCHAR(64) DEFAULT ''")
    _add_column_if_missing("users", "apple_sub", "VARCHAR(64) DEFAULT ''")
    _add_column_if_missing("users", "apple_refresh_token", "TEXT DEFAULT ''")
    _add_column_if_missing("users", "stt_limit_seconds", "INTEGER")
    _add_column_if_missing("users", "phone", "VARCHAR(32)")
    _add_column_if_missing("users", "age", "INTEGER")
    _add_column_if_missing("users", "gender", "VARCHAR(32)")
    _add_column_if_missing("users", "onboarding_completed", "BOOLEAN DEFAULT FALSE")
    _add_column_if_missing("usage_sessions", "audio_key", "VARCHAR(400) DEFAULT ''")
    _add_column_if_missing("usage_sessions", "notes_key", "VARCHAR(400) DEFAULT ''")
    _add_column_if_missing("usage_sessions", "kept", "INTEGER DEFAULT 1")
    _add_column_if_missing("usage_sessions", "scene", "VARCHAR(32) DEFAULT ''")
    _add_column_if_missing("usage_sessions", "discarded_at", "TIMESTAMP")
    _add_column_if_missing("usage_sessions", "title_source", "VARCHAR(16) DEFAULT 'preview'")
    _add_column_if_missing("history_items", "speaker", "VARCHAR(64) DEFAULT ''")
    _add_column_if_missing("email_otps", "code_plain", "VARCHAR(6) DEFAULT ''")


@contextmanager
def db_session() -> Iterator[Session]:
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


init_db()
