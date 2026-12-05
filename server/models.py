from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from server.db import Base, engine, utcnow


class MeetingReportJob(Base):
    __tablename__ = "meeting_report_jobs"
    __table_args__ = (UniqueConstraint("user_id", "idem_key"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    idem_key: Mapped[str] = mapped_column(String(256))
    session_id: Mapped[str] = mapped_column(String(256))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_s: Mapped[float]
    lang_hint: Mapped[str | None]
    source: Mapped[str]
    state: Mapped[str] = mapped_column(index=True)
    storage: Mapped[str]
    part_size: Mapped[int]
    parts_json: Mapped[dict] = mapped_column(JSON, default=dict)
    whole_hash: Mapped[str | None]
    direct_url: Mapped[str | None]
    provider: Mapped[str]
    provider_ref: Mapped[str | None]
    webhook_token: Mapped[str]
    transcript_source: Mapped[str | None]
    device_lines: Mapped[list] = mapped_column(JSON)
    transcript_json: Mapped[list | None] = mapped_column(JSON)
    report_json: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[dict | None] = mapped_column(JSON)
    attempts: Mapped[int] = mapped_column(default=0)
    report_attempts: Mapped[int] = mapped_column(default=0)
    vendor_delete_attempts: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    charged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    audio_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    vendor_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    vendor_delete_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AppleRevokePending(Base):
    """S-02: one Apple refresh token still waiting to be revoked.

    Deliberately NOT a foreign key to ``users``: the row must outlive the soft
    delete (and a restart) on its own, and it holds the original ciphertext so a
    retry never needs the plaintext again. ``idem_key`` is the ciphertext hash,
    so the same token can never be queued twice while two different tokens of
    the same account keep two separate rows.
    """

    __tablename__ = "apple_revoke_pending"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    idem_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    token_ct: Mapped[str] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(default=0)
    last_outcome: Mapped[str] = mapped_column(String(32), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    next_retry_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    # Claim ownership. A worker finalises only while it still holds this token, so
    # a worker whose lease expired cannot delete or re-schedule the row another
    # worker has since claimed.
    lease_token: Mapped[str] = mapped_column(String(32), default="")


def _ensure_tables() -> None:
    """Create this module's tables as soon as the models exist.

    ``server/db.py`` calls ``init_db()`` (``Base.metadata.create_all(engine)``) at
    import time, and that runs before this module has registered
    ``MeetingReportJob`` in ``Base.metadata`` — so any process that imported
    ``db`` first (the test database, for one) never got ``meeting_report_jobs``
    and ``meter.delete_user_data`` raised ``no such table``. Creating the table
    here covers every caller regardless of import order; ``init_db()`` still owns
    the rest of the schema and creates this table too once the model is
    registered.
    """
    Base.metadata.create_all(
        bind=engine,
        tables=[MeetingReportJob.__table__, AppleRevokePending.__table__],
        checkfirst=True,
    )


_ensure_tables()
