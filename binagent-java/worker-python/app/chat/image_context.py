"""Validate image inputs and resolve per-image requirement snapshots."""

import json
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select

from app.models import ChatAttachment, ChatMessage, GenerationJob, GenerationJobInput


def parse_context(form):
    def attachment_id(value):
        return str(UUID(value))

    try:
        base = attachment_id(form["base_attachment_id"]) if "base_attachment_id" in form else None
        references = None
        if "reference_order" in form:
            raw = form.get("reference_order")
            if not isinstance(raw, str):
                raise TypeError
            order = json.loads(raw)
            if not isinstance(order, list) or len(order) > 4:
                raise ValueError
            references = []
            for entry in order:
                if not isinstance(entry, dict):
                    raise TypeError
                if set(entry) == {"upload_index"} and type(entry["upload_index"]) is int:
                    references.append(entry["upload_index"])
                elif set(entry) == {"attachment_id"}:
                    references.append(attachment_id(entry["attachment_id"]))
                else:
                    raise ValueError
        return base, references
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(422, "底图或参考图顺序格式无效") from None


def owned_attachment(db, conversation_id, image_id, before, *, base=False):
    query = (
        select(ChatAttachment)
        .join(ChatMessage)
        .where(
            ChatAttachment.id == image_id,
            ChatMessage.conversation_id == conversation_id,
            ChatMessage.sequence < before,
        )
    )
    if base:
        query = query.where(ChatAttachment.kind == "output")
    return db.scalar(query)


def job_requirements_for_output(db, conversation_id: str, attachment_id: str) -> list[dict]:
    reqs = db.scalar(
        select(GenerationJob.requirements)
        .join(ChatAttachment, ChatAttachment.message_id == GenerationJob.output_message_id)
        .where(
            ChatAttachment.id == attachment_id,
            ChatAttachment.kind == "output",
            GenerationJob.conversation_id == conversation_id,
        )
    )
    return [dict(item) for item in reqs] if isinstance(reqs, list) else []


def load_turn_state(db, conversation, *, locked_base_id: str | None = None):
    if (
        locked_base_id is not None
        and owned_attachment(
            db, conversation.id, locked_base_id, conversation.next_sequence, base=True
        )
        is None
    ):
        raise HTTPException(404, "底图或参考图不存在")

    recent_rows = list(
        reversed(
            db.scalars(
                select(ChatMessage)
                .where(ChatMessage.conversation_id == conversation.id)
                .order_by(ChatMessage.sequence.desc())
                .limit(8)
            ).all()
        )
    )
    recent_messages = tuple({"role": item.role, "text": item.text} for item in recent_rows)

    last_user = db.scalar(
        select(ChatMessage)
        .where(
            ChatMessage.conversation_id == conversation.id,
            ChatMessage.role == "user",
        )
        .order_by(ChatMessage.sequence.desc())
        .limit(1)
    )
    pending = None
    if (
        last_user is not None
        and isinstance(last_user.analysis, dict)
        and last_user.analysis.get("status") == "needs_clarification"
    ):
        saved_refs = last_user.analysis.get("reference_attachment_ids")
        if saved_refs is None:
            saved_refs = list(
                db.scalars(
                    select(ChatAttachment.id)
                    .where(
                        ChatAttachment.message_id == last_user.id,
                        ChatAttachment.kind == "reference",
                    )
                    .order_by(ChatAttachment.position, ChatAttachment.id)
                ).all()
            )
        pending = {
            "message_id": last_user.id,
            "intent": last_user.analysis.get("intent") or "create",
            "question": last_user.analysis.get("question") or "",
            "prompt": last_user.analysis.get("prompt") or last_user.text,
            "base_attachment_id": last_user.analysis.get("base_attachment_id"),
            "draft_requirements": list(last_user.analysis.get("draft_requirements") or ()),
            "reference_attachment_ids": list(saved_refs),
        }

    output_rows = list(
        reversed(
            db.execute(
                select(
                    ChatAttachment.id,
                    GenerationJob.original_prompt,
                    GenerationJob.requirements,
                )
                .join(ChatMessage, ChatMessage.id == ChatAttachment.message_id)
                .join(GenerationJob, GenerationJob.output_message_id == ChatMessage.id)
                .where(
                    ChatAttachment.kind == "output",
                    ChatMessage.conversation_id == conversation.id,
                    GenerationJob.conversation_id == conversation.id,
                )
                .order_by(ChatMessage.sequence.desc(), ChatAttachment.position.asc())
                .limit(6)
            ).all()
        )
    )
    outputs = [
        {
            "attachment_id": att_id,
            "prompt": prompt,
            "requirements": list(reqs or ()),
        }
        for att_id, prompt, reqs in output_rows
    ]
    if locked_base_id and all(item["attachment_id"] != locked_base_id for item in outputs):
        locked_row = db.execute(
            select(GenerationJob.original_prompt, GenerationJob.requirements)
            .join(ChatAttachment, ChatAttachment.message_id == GenerationJob.output_message_id)
            .where(
                ChatAttachment.id == locked_base_id,
                ChatAttachment.kind == "output",
                GenerationJob.conversation_id == conversation.id,
            )
        ).one_or_none()
        outputs.append(
            {
                "attachment_id": locked_base_id,
                "prompt": locked_row[0] if locked_row else "",
                "requirements": list(locked_row[1] or ()) if locked_row else [],
            }
        )
    return recent_messages, pending, tuple(outputs)


def resolve_inputs(
    db,
    conversation,
    message_id,
    base,
    order,
    upload_count,
    *,
    inherited_reference_ids=(),
):
    uploads = list(
        db.scalars(
            select(ChatAttachment)
            .where(ChatAttachment.message_id == message_id)
            .order_by(ChatAttachment.position)
        )
    )
    if order is None:
        order = [*inherited_reference_ids, *range(upload_count)]
    indexes = [item for item in order if type(item) is int]
    if (
        sorted(indexes) != list(range(upload_count))
        or len(uploads) != upload_count
        or len(order) + bool(base) > 4
    ):
        raise HTTPException(422, "请按顺序提供每张参考图，含底图最多 4 张")
    inputs = []
    if base:
        inputs.append(
            (
                owned_attachment(db, conversation.id, base, conversation.next_sequence, base=True),
                "base",
            )
        )
    for item in order:
        image = (
            uploads[item]
            if type(item) is int
            else owned_attachment(db, conversation.id, item, conversation.next_sequence)
        )
        inputs.append((image, "reference"))
    if any(image is None for image, _ in inputs):
        raise HTTPException(404, "底图或参考图不存在")
    if len({image.id for image, _ in inputs}) != len(inputs):
        raise HTTPException(422, "不能重复引用同一张图片")
    if sum(image.size_bytes for image, _ in inputs) > 96 * 1024 * 1024:
        raise HTTPException(422, "参考图片总大小过大")
    return inputs


def save_inputs(db, job_id: str, inputs):
    for position, (image, role) in enumerate(inputs):
        db.add(
            GenerationJobInput(job_id=job_id, position=position, attachment_id=image.id, role=role)
        )


def load_job_images(db, job: GenerationJob) -> tuple[bytes, ...]:
    source = db.get(ChatMessage, job.user_message_id)
    inputs = list(
        db.scalars(
            select(GenerationJobInput)
            .where(GenerationJobInput.job_id == job.id)
            .order_by(GenerationJobInput.position)
        )
    )
    if not inputs:
        return tuple(
            db.scalars(
                select(ChatAttachment.data)
                .where(
                    ChatAttachment.message_id == job.user_message_id,
                    ChatAttachment.kind == "reference",
                )
                .order_by(ChatAttachment.position, ChatAttachment.id)
            )
        )
    images = []
    for item in inputs:
        upload = (
            db.scalar(
                select(ChatAttachment).where(
                    ChatAttachment.id == item.attachment_id,
                    ChatAttachment.message_id == source.id,
                    ChatAttachment.kind == "reference",
                )
            )
            if item.role == "reference"
            else None
        )
        image = upload or owned_attachment(
            db, job.conversation_id, item.attachment_id, source.sequence, base=item.role == "base"
        )
        if image is None:
            raise ValueError("Missing or unauthorized image snapshot")
        images.append(image.data)
    return tuple(images)
