from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import case, func, literal, or_, select, tuple_
from sqlalchemy.orm import aliased

from app.chat.image_context import job_requirements_for_output, resolve_inputs, save_inputs
from app.chat.images import ValidatedImage
from app.chat.previews import make_preview
from app.generation.options import dimensions
from app.models import ChatAttachment, ChatMessage, Conversation, GenerationJob


def timestamp(value):
    return datetime.fromtimestamp(value, UTC).isoformat()


def owned_conversation(db, conversation_id, user_id, lock=False):
    statement = select(Conversation).where(
        Conversation.id == conversation_id, Conversation.user_id == user_id
    )
    if lock:
        statement = statement.with_for_update()
    conversation = db.scalar(statement)
    if conversation is None:
        raise HTTPException(404, "对话不存在")
    return conversation


def conversation_view(conversation):
    return {
        "id": conversation.id,
        "title": conversation.title,
        "pinned": conversation.pinned,
        "created_at": timestamp(conversation.created_at),
        "updated_at": timestamp(conversation.updated_at),
    }


def select_jobs():
    """Read the job and its position in the worker's FIFO queue in one snapshot."""
    # PostgreSQL generic plans need literal predicates to match the partial indexes.
    ahead = aliased(GenerationJob)
    queued_ahead = (
        select(func.count())
        .select_from(ahead)
        .where(
            ahead.status == literal("queued", literal_execute=True),
            tuple_(ahead.created_at, ahead.id) < tuple_(GenerationJob.created_at, GenerationJob.id),
        )
        .correlate(GenerationJob)
        .scalar_subquery()
    )
    processing = (
        select(func.count())
        .select_from(ahead)
        .where(ahead.status == literal("processing", literal_execute=True))
        .scalar_subquery()
    )
    return select(
        GenerationJob,
        case((GenerationJob.status == "queued", queued_ahead + 1)),
        case((GenerationJob.status == "queued", queued_ahead + processing)),
    )


def job_view(job, queue_position, jobs_ahead):
    return {
        "id": job.id,
        "conversation_id": job.conversation_id,
        "status": job.status,
        "queue_position": queue_position,
        "jobs_ahead": jobs_ahead,
        "original_prompt": job.original_prompt,
        "aspect_ratio": job.aspect_ratio,
        "resolution": job.resolution,
        "generation_mode": job.generation_mode,
        "width": dimensions(job.aspect_ratio, job.resolution)[0],
        "height": dimensions(job.aspect_ratio, job.resolution)[1],
        "enhanced_prompt": job.enhanced_prompt,
        "error_message": job.error_message,
        "output_message_id": job.output_message_id,
        "updated_at": timestamp(job.updated_at),
    }


def messages_view(db, messages):
    ids = [message.id for message in messages]
    attachments = {}
    jobs = {}
    if ids:
        for image in db.scalars(
            select(ChatAttachment)
            .where(ChatAttachment.message_id.in_(ids))
            .order_by(ChatAttachment.position, ChatAttachment.id)
        ):
            attachments.setdefault(image.message_id, []).append(
                {
                    "id": image.id,
                    "kind": image.kind,
                    "mime_type": image.mime_type,
                    "width": image.width,
                    "height": image.height,
                    "size_bytes": image.size_bytes,
                    "url": f"/api/attachments/{image.id}",
                    "preview_url": f"/api/attachments/{image.id}/preview",
                    "watermark_id": image.watermark_id,
                    "watermark_verified": image.watermark_verified,
                    "output_sha256": image.output_sha256,
                }
            )
        for job, position, ahead in db.execute(
            select_jobs().where(
                or_(
                    GenerationJob.status_message_id.in_(ids),
                    GenerationJob.output_message_id.in_(ids),
                )
            )
        ):
            view = job_view(job, position, ahead)
            jobs[job.status_message_id] = view
            if job.output_message_id:
                jobs[job.output_message_id] = view
    return [
        {
            "id": message.id,
            "sequence": message.sequence,
            "role": message.role,
            "text": message.text,
            "intent": message.analysis.get("intent")
            if isinstance(message.analysis, dict)
            else None,
            "intent_status": (
                message.analysis.get("status") if isinstance(message.analysis, dict) else None
            ),
            "created_at": timestamp(message.created_at),
            "attachments": attachments.get(message.id, []),
            "job": jobs.get(message.id),
        }
        for message in messages
    ]


def attach(db, message_id: str, images: list[ValidatedImage], kind: str, watermark=None):
    rows = []
    for position, image in enumerate(images):
        row = ChatAttachment(
            message_id=message_id,
            kind=kind,
            position=position,
            data=image.data,
            preview_data=make_preview(image.data),
            mime_type=image.mime_type,
            width=image.width,
            height=image.height,
            size_bytes=len(image.data),
            watermark_id=watermark.watermark_id if watermark else None,
            watermark_verified=watermark is not None,
            output_sha256=watermark.sha256 if watermark else None,
        )
        db.add(row)
        rows.append(row)
    return rows


def existing_turn(db, conversation, client_id):
    existing = db.scalar(
        select(ChatMessage).where(
            ChatMessage.conversation_id == conversation.id,
            ChatMessage.client_message_id == client_id,
        )
    )
    if existing is None:
        return None
    job = db.scalar(select(GenerationJob).where(GenerationJob.user_message_id == existing.id))
    message_ids = [existing]
    if job is not None:
        message_ids.append(db.get(ChatMessage, job.status_message_id))
    else:
        message_ids.append(
            db.scalar(
                select(ChatMessage).where(
                    ChatMessage.conversation_id == conversation.id,
                    ChatMessage.sequence == existing.sequence + 1,
                )
            )
        )
    return {
        "conversation": conversation_view(conversation),
        "messages": messages_view(db, [item for item in message_ids if item is not None]),
    }


def save_turn(
    db,
    conversation,
    text,
    images,
    client_id,
    now,
    aspect_ratio="1:1",
    settings=None,
    resolution="4K",
    *,
    generation_mode="normal",
    context_options=None,
    job_prompt=None,
    analysis=None,
    requirements=None,
    inherited_reference_ids=(),
):
    existing = existing_turn(db, conversation, client_id)
    if existing is not None:
        return existing, False
    active = settings is not None and settings.generation_enabled
    use_inputs = active and (
        settings.context_enabled or analysis is not None or bool(inherited_reference_ids)
    )
    if context_options is not None and not use_inputs:
        raise HTTPException(422, "当前不可继续编辑历史图片")
    if generation_mode == "fast" and (not active or not settings.fast_generation_available):
        raise HTTPException(422, "Fast 模式暂不可用，请选择正常模式")
    effective_prompt = text if job_prompt is None else job_prompt
    if active:
        if not effective_prompt:
            raise HTTPException(422, "请描述希望如何创作或修改参考图片")
        pending = db.scalar(
            select(func.count())
            .select_from(GenerationJob)
            .join(Conversation)
            .where(
                Conversation.user_id == conversation.user_id,
                GenerationJob.status.in_(("queued", "processing")),
            )
        )
        if pending >= settings.generation_max_pending_per_user:
            raise HTTPException(429, "待生成任务较多，请等待现有任务完成后再发送")
    sequence = conversation.next_sequence
    user_message = ChatMessage(
        conversation_id=conversation.id,
        sequence=sequence,
        role="user",
        text=text,
        client_message_id=client_id,
        analysis=analysis,
        created_at=now,
    )
    status = ChatMessage(
        conversation_id=conversation.id,
        sequence=sequence + 1,
        role="system",
        text=(
            (
                "GPU 暂不可用，创作请求已保存并排队，服务恢复后继续生成。"
                if settings.generation_paused
                else "创作请求已排队，生成完成后会自动显示。"
            )
            if active
            else "创作请求已保存，等待模型服务接入。你可以继续补充描述或参考图。"
        ),
        created_at=now,
    )
    db.add_all([user_message, status])
    db.flush()
    attach(db, user_message.id, images, "reference")

    base, order = context_options if context_options is not None else (None, None)
    if requirements is None and base is not None:
        inherited = job_requirements_for_output(db, conversation.id, base)
        if inherited:
            requirements = inherited

    job = GenerationJob(
        conversation_id=conversation.id,
        user_message_id=user_message.id,
        status_message_id=status.id,
        status="queued" if active else "awaiting_service",
        original_prompt=effective_prompt,
        aspect_ratio=aspect_ratio,
        resolution=resolution,
        generation_mode=generation_mode,
        requirements=requirements,
        created_at=now,
        updated_at=now,
    )
    db.add(job)
    if use_inputs:
        db.flush()
        inputs = (
            resolve_inputs(
                db,
                conversation,
                user_message.id,
                base,
                order,
                len(images),
                inherited_reference_ids=inherited_reference_ids,
            )
            if (base or order is not None or images or inherited_reference_ids)
            else []
        )
        if inputs:
            save_inputs(db, job.id, inputs)
    conversation.next_sequence += 2
    conversation.updated_at = now
    if sequence == 1 and not conversation.title_customized:
        conversation.title = (
            " ".join(effective_prompt.split())[:60] if effective_prompt else "参考图创作"
        )
    db.flush()
    return {
        "conversation": conversation_view(conversation),
        "messages": messages_view(db, [user_message, status]),
    }, True


def save_analysis_turn(
    db,
    conversation,
    text,
    images,
    client_id,
    now,
    *,
    reply_text: str,
    analysis: dict,
    inherited_reference_ids=(),
):
    existing = existing_turn(db, conversation, client_id)
    if existing is not None:
        return existing, False
    sequence = conversation.next_sequence
    stored_analysis = dict(analysis)
    user_message = ChatMessage(
        conversation_id=conversation.id,
        sequence=sequence,
        role="user",
        text=text,
        client_message_id=client_id,
        analysis=stored_analysis,
        created_at=now,
    )
    assistant = ChatMessage(
        conversation_id=conversation.id,
        sequence=sequence + 1,
        role="assistant",
        text=reply_text,
        created_at=now,
    )
    db.add_all([user_message, assistant])
    db.flush()
    uploaded_rows = attach(db, user_message.id, images, "reference")
    db.flush()
    if stored_analysis.get("status") == "needs_clarification":
        combined_refs = [*inherited_reference_ids, *(row.id for row in uploaded_rows)]
        if len(combined_refs) + bool(stored_analysis.get("base_attachment_id")) > 4:
            raise HTTPException(422, "请按顺序提供每张参考图，含底图最多 4 张")
        stored_analysis["reference_attachment_ids"] = combined_refs
        user_message.analysis = stored_analysis
    conversation.next_sequence += 2
    conversation.updated_at = now
    if sequence == 1 and not conversation.title_customized:
        conversation.title = " ".join(text.split())[:60] if text else "参考图创作"
    db.flush()
    return {
        "conversation": conversation_view(conversation),
        "messages": messages_view(db, [user_message, assistant]),
    }, True
