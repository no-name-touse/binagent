"""Trusted worker integration boundary. No public callback or model HTTP assumptions.

set_job_state/publish_result use short transactions and must never wrap an actual
model call in a database transaction.
"""

import hashlib
import time

from sqlalchemy import select

from app.chat.images import MAX_IMAGES, MAX_OUTPUT_BYTES, validate_image
from app.chat.service import attach
from app.db import transaction
from app.generation.watermark import WatermarkProof
from app.models import ChatMessage, Conversation, GenerationJob


def lock_job(db, job_id):
    # Every operation that mutates messages first locks its conversation.
    conversation_id = db.scalar(
        select(GenerationJob.conversation_id).where(GenerationJob.id == job_id)
    )
    if conversation_id is None:
        raise ValueError("Generation job not found")
    conversation = db.scalar(
        select(Conversation).where(Conversation.id == conversation_id).with_for_update()
    )
    if conversation is None:
        raise ValueError("Conversation deleted")
    job = db.scalar(select(GenerationJob).where(GenerationJob.id == job_id).with_for_update())
    if job is None:
        raise ValueError("Generation job deleted")
    return conversation, job


def set_job_state(
    engine,
    job_id: str,
    status: str,
    *,
    enhanced_prompt: str | None = None,
    error_message: str | None = None,
):
    if status not in {"queued", "processing", "failed"}:
        raise ValueError("Use publish_result for successful output")
    if enhanced_prompt is not None and len(enhanced_prompt) > 12000:
        raise ValueError("Enhanced prompt exceeds 12000 characters")
    with transaction(engine) as db:
        _, job = lock_job(db, job_id)
        if job.status == "succeeded":
            raise ValueError("Successful jobs are immutable")
        if job.status == "processing" and status == "queued":
            raise ValueError("A running job cannot be requeued")
        job.status = status
        if enhanced_prompt is not None:
            job.enhanced_prompt = enhanced_prompt
        # Only supply a safe user-facing error, never raw provider exceptions/secrets.
        job.error_message = (
            (error_message or "生成失败，请重新发送或稍后重试")[:500]
            if status == "failed"
            else None
        )
        job.updated_at = int(time.time())


def publish_result(
    engine, job_id: str, text: str, images: list[bytes], *, watermark: WatermarkProof | None = None
) -> str:
    if not 1 <= len(images) <= MAX_IMAGES or len(text) > 6000:
        raise ValueError("A result requires 1–4 images and at most 6000 characters")
    if watermark and (
        len(images) != 1 or hashlib.sha256(images[0]).hexdigest() != watermark.sha256
    ):
        raise ValueError("Watermark proof does not match final image bytes")
    validated = [
        validate_image(
            image, max_bytes=MAX_OUTPUT_BYTES, preserve_verified_png=watermark is not None
        )
        for image in images
    ]
    with transaction(engine) as db:
        conversation, job = lock_job(db, job_id)
        if job.status == "succeeded":
            return job.output_message_id
        if job.status not in {"queued", "processing"}:
            raise ValueError("Mark job queued/processing before publishing")
        if job.watermark_id != (watermark.watermark_id if watermark else None):
            raise ValueError("Reserved watermark ID and proof must match before publication")
        now = int(time.time())
        message = ChatMessage(
            conversation_id=conversation.id,
            sequence=conversation.next_sequence,
            role="assistant",
            text=text,
            created_at=now,
        )
        db.add(message)
        db.flush()
        attach(db, message.id, validated, "output", watermark)
        conversation.next_sequence += 1
        conversation.updated_at = now
        job.status = "succeeded"
        job.error_message = None
        job.updated_at = now
        job.output_message_id = message.id
        return message.id
