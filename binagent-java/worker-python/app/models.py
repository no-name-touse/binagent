import time
import uuid

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    nickname: Mapped[str] = mapped_column(String(40))
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[int] = mapped_column(BigInteger, default=lambda: int(time.time()))
    updated_at: Mapped[int] = mapped_column(BigInteger)
    last_login_at: Mapped[int] = mapped_column(BigInteger)


class EmailCode(Base):
    __tablename__ = "email_login_codes"
    email: Mapped[str] = mapped_column(String(254), primary_key=True)
    digest: Mapped[str] = mapped_column(String(64), default="")
    expires_at: Mapped[int] = mapped_column(BigInteger, default=0, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    consumed: Mapped[bool] = mapped_column(Boolean, default=True)
    last_sent_at: Mapped[int] = mapped_column(BigInteger, default=0)


class PasswordResetCode(Base):
    __tablename__ = "password_reset_codes"
    email: Mapped[str] = mapped_column(String(254), primary_key=True)
    digest: Mapped[str] = mapped_column(String(64), default="")
    password_fingerprint: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[int] = mapped_column(BigInteger, default=0, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    consumed: Mapped[bool] = mapped_column(Boolean, default=True)
    last_sent_at: Mapped[int] = mapped_column(BigInteger, default=0, index=True)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[int] = mapped_column(BigInteger)
    expires_at: Mapped[int] = mapped_column(BigInteger, index=True)


class RateLimit(Base):
    __tablename__ = "auth_rate_limits"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    count: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[int] = mapped_column(BigInteger, index=True)


Index("ix_email_login_codes_last_sent_at", EmailCode.last_sent_at)


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(80), default="新对话")
    pinned: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    title_customized: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    next_sequence: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[int] = mapped_column(BigInteger, index=True)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "sequence", name="uq_message_sequence"),
        UniqueConstraint("conversation_id", "client_message_id", name="uq_message_client_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    sequence: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    client_message_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    analysis: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[int] = mapped_column(BigInteger)


class ChatAttachment(Base):
    __tablename__ = "chat_attachments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    message_id: Mapped[str] = mapped_column(
        ForeignKey("chat_messages.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16))
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    mime_type: Mapped[str] = mapped_column(String(32))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    size_bytes: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    preview_data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    watermark_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    watermark_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    output_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)


class GenerationJob(Base):
    __tablename__ = "generation_jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    user_message_id: Mapped[str] = mapped_column(
        ForeignKey("chat_messages.id", ondelete="CASCADE"), unique=True
    )
    status_message_id: Mapped[str] = mapped_column(
        ForeignKey("chat_messages.id", ondelete="CASCADE"), unique=True
    )
    output_message_id: Mapped[str | None] = mapped_column(
        ForeignKey("chat_messages.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(24), default="awaiting_service")
    original_prompt: Mapped[str] = mapped_column(Text)
    aspect_ratio: Mapped[str] = mapped_column(String(8), default="1:1", server_default="1:1")
    resolution: Mapped[str] = mapped_column(String(2), default="4K", server_default="4K")
    generation_mode: Mapped[str] = mapped_column(
        String(6), default="normal", server_default="normal"
    )
    enhanced_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    requirements: Mapped[list | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[int] = mapped_column(BigInteger)
    watermark_id: Mapped[str | None] = mapped_column(String(20), nullable=True)


Index("uq_generation_watermark_id", GenerationJob.watermark_id, unique=True)
Index("uq_attachment_watermark_id", ChatAttachment.watermark_id, unique=True)


class GenerationJobInput(Base):
    __tablename__ = "generation_job_inputs"
    __table_args__ = (
        CheckConstraint("position >= 0 AND position < 4"),
        CheckConstraint("role IN ('base', 'reference') AND (role <> 'base' OR position = 0)"),
        UniqueConstraint("job_id", "attachment_id"),
    )
    job_id: Mapped[str] = mapped_column(
        ForeignKey("generation_jobs.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    attachment_id: Mapped[str] = mapped_column(
        ForeignKey("chat_attachments.id", deferrable=True, initially="DEFERRED"), index=True
    )
    role: Mapped[str] = mapped_column(String(16))


Index("ix_generation_jobs_output_message", GenerationJob.output_message_id)
Index(
    "ix_generation_jobs_queued_order",
    GenerationJob.created_at,
    GenerationJob.id,
    postgresql_where=GenerationJob.status == "queued",
    sqlite_where=GenerationJob.status == "queued",
)
Index(
    "ix_generation_jobs_processing",
    GenerationJob.status,
    postgresql_where=GenerationJob.status == "processing",
    sqlite_where=GenerationJob.status == "processing",
)
