import logging
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, StrictBool
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from app.auth import current_user
from app.chat.image_context import load_turn_state, parse_context
from app.chat.images import MAX_IMAGE_BYTES, MAX_IMAGES, validate_image
from app.chat.intent import IntentAnalysisError, analyze, merge_requirements
from app.chat.previews import make_preview
from app.chat.service import (
    conversation_view,
    existing_turn,
    job_view,
    messages_view,
    owned_conversation,
    save_analysis_turn,
    save_turn,
    select_jobs,
)
from app.db import transaction
from app.generation.options import RATIOS, RESOLUTIONS
from app.models import ChatAttachment, ChatMessage, Conversation, GenerationJob, User
from tools.content_moderation.content_moderation import ContentModerator

router = APIRouter(prefix="/api", tags=["creative chat"])
logger = logging.getLogger("binagent.chat")


class ConversationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = None
    pinned: StrictBool | None = None


def _resolve_baseline_requirements(decision, pending, explicit_base, recent_outputs):
    by_output = {item["attachment_id"]: item["requirements"] for item in recent_outputs}
    effective_base = explicit_base or decision.target_base_id
    if decision.resolved_pending and pending is not None:
        if effective_base is None and decision.intent == "edit":
            effective_base = pending.get("base_attachment_id")
        baseline = list(pending.get("draft_requirements") or ())
        if not baseline and effective_base in by_output and decision.intent == "edit":
            baseline = list(by_output[effective_base])
        return effective_base, baseline
    if decision.intent == "edit" and effective_base in by_output:
        return effective_base, list(by_output[effective_base])
    return (effective_base if decision.intent == "edit" else None), []


@router.get("/generation/capabilities")
def generation_capabilities(request: Request):
    with Session(request.app.state.engine) as db:
        current_user(request, db)
    active = request.app.state.settings.generation_enabled
    paused = active and request.app.state.settings.generation_paused
    return {
        "enabled": active,
        "model": "MiniMax-H3-Image" if active else None,
        "reference_images": True,
        "image_context": active
        and (
            request.app.state.settings.context_enabled
            or request.app.state.settings.intent_analysis_enabled
        ),
        "intent_analysis": active and request.app.state.settings.intent_analysis_enabled,
        "paused": paused,
        "resolutions": list(RESOLUTIONS),
        "generation_modes": (
            ["normal", "fast"]
            if request.app.state.settings.fast_generation_available
            else ["normal"]
        ),
        "watermark_enabled": active and request.app.state.settings.watermark_enabled,
        "aspect_ratios": list(RATIOS),
        "note": (
            (
                "GPU 暂不可用，请求可保存并排队；恢复后继续生成。"
                if paused
                else "MiniMax H3 · 支持文字与参考图 · 1K / 2K / 4K。支持提示词增强。"
                if request.app.state.settings.prompt_pe_enabled
                else "MiniMax H3 · 支持文字与参考图 · 1K / 2K / 4K。"
            )
            if active
            else "对话与参考图已支持保存；生图服务正在接入中。"
        ),
    }


@router.get("/conversations")
def list_conversations(
    request: Request, offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100)
):
    with Session(request.app.state.engine) as db:
        user = current_user(request, db)
        items = list(
            db.scalars(
                select(Conversation)
                .where(Conversation.user_id == user.id)
                .order_by(
                    Conversation.pinned.desc(),
                    Conversation.updated_at.desc(),
                    Conversation.id.desc(),
                )
                .offset(offset)
                .limit(limit + 1)
            )
        )
        return {
            "items": [conversation_view(c) for c in items[:limit]],
            "next_offset": offset + limit if len(items) > limit else None,
        }


@router.post("/conversations", status_code=201)
def create_conversation(request: Request):
    now = int(request.app.state.clock())
    with transaction(request.app.state.engine) as db:
        user = current_user(request, db)
        conversation = Conversation(
            user_id=user.id, title="新对话", next_sequence=1, created_at=now, updated_at=now
        )
        db.add(conversation)
        db.flush()
        return conversation_view(conversation)


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, request: Request):
    with Session(request.app.state.engine) as db:
        user = current_user(request, db)
        return conversation_view(owned_conversation(db, conversation_id, user.id))


@router.patch("/conversations/{conversation_id}")
def update_conversation(conversation_id: str, payload: ConversationUpdate, request: Request):
    with transaction(request.app.state.engine) as db:
        user = current_user(request, db)
        conversation = owned_conversation(db, conversation_id, user.id, lock=True)
        fields = payload.model_fields_set
        if not fields:
            raise HTTPException(422, "请提供对话名称或置顶状态")
        if "title" in fields:
            title = (payload.title or "").strip()
            if not 1 <= len(title) <= 80 or any(
                ord(c) < 32 or 127 <= ord(c) <= 159 or 0xD800 <= ord(c) <= 0xDFFF for c in title
            ):
                raise HTTPException(422, "请输入 1 到 80 个字符的对话名称")
            conversation.title = title
            conversation.title_customized = True
        if "pinned" in fields:
            if payload.pinned is None:
                raise HTTPException(422, "置顶状态无效")
            conversation.pinned = payload.pinned
        return conversation_view(conversation)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: str, request: Request):
    with transaction(request.app.state.engine) as db:
        user = current_user(request, db)
        owned_conversation(db, conversation_id, user.id, lock=True)
        db.execute(delete(Conversation).where(Conversation.id == conversation_id))
    return Response(status_code=204)


@router.get("/conversations/{conversation_id}/messages")
def get_messages(
    conversation_id: str,
    request: Request,
    before: int | None = Query(None, ge=1),
    after: int | None = Query(None, ge=0),
    limit: int | None = Query(40, ge=1, le=100),
):
    if before is not None and after is not None:
        raise HTTPException(422, "不能同时指定 before 和 after")
    with Session(request.app.state.engine) as db:
        user = current_user(request, db)
        owned_conversation(db, conversation_id, user.id)
        query = select(ChatMessage).where(ChatMessage.conversation_id == conversation_id)
        if before is not None:
            query = query.where(ChatMessage.sequence < before)
        if after is not None:
            query = query.where(ChatMessage.sequence > after)
        order = ChatMessage.sequence.asc() if after is not None else ChatMessage.sequence.desc()
        items = list(db.scalars(query.order_by(order).limit(limit + 1)))
        page = items[:limit] if after is not None else list(reversed(items[:limit]))
        return {
            "messages": messages_view(db, page),
            "next_before": page[0].sequence if after is None and len(items) > limit else None,
            "next_after": page[-1].sequence if after is not None and len(items) > limit else None,
        }


@router.post("/conversations/{conversation_id}/messages", status_code=201)
async def post_message(conversation_id: str, request: Request, response: Response):
    with Session(request.app.state.engine) as db:
        user = current_user(request, db)
        user_id = user.id
        owned_conversation(db, conversation_id, user_id)
    context_fields = {"base_attachment_id", "reference_order"}
    fields = {
        "text",
        "client_message_id",
        "aspect_ratio",
        "resolution",
        "generation_mode",
        *context_fields,
    }
    async with request.form(
        max_files=MAX_IMAGES + 1, max_fields=len(fields), max_part_size=32_000
    ) as form:
        if set(form.keys()) - {*fields, "files"}:
            raise HTTPException(422, "请求包含不支持的字段")
        if any(len(form.getlist(field)) > 1 for field in fields):
            raise HTTPException(422, "文字字段不能重复")
        text = form.get("text", "")
        key = form.get("client_message_id", "")
        aspect_ratio = form.get("aspect_ratio", "1:1")
        resolution = form.get("resolution", "4K")
        generation_mode = form.get("generation_mode", "normal")
        context_options = parse_context(form) if context_fields.intersection(form.keys()) else None
        if not isinstance(generation_mode, str) or generation_mode not in ("normal", "fast"):
            raise HTTPException(422, "请选择有效的生图模式")
        if not isinstance(resolution, str) or resolution not in RESOLUTIONS:
            raise HTTPException(422, "请选择有效图片分辨率")
        if not isinstance(aspect_ratio, str) or aspect_ratio not in {
            "1:1",
            "16:9",
            "9:16",
            "4:3",
            "3:4",
        }:
            raise HTTPException(422, "请选择有效画面比例")
        if not isinstance(text, str) or len(text) > 6000 or not isinstance(key, str):
            raise HTTPException(422, "文字不能超过 6000 字")
        try:
            client_id = str(UUID(key))
        except ValueError:
            raise HTTPException(422, "消息标识无效") from None
        files = form.getlist("files")
        if len(files) > MAX_IMAGES or any(not isinstance(file, UploadFile) for file in files):
            raise HTTPException(422, "每次最多上传 4 张图片")
        text = text.strip()
        if not text and not files:
            raise HTTPException(422, "请输入描述或上传参考图片")
        images = []
        for file in files:
            images.append(
                await run_in_threadpool(validate_image, await file.read(MAX_IMAGE_BYTES + 1))
            )

    settings = request.app.state.settings
    engine = request.app.state.engine

    def find_replay():
        with Session(engine) as db:
            user = current_user(request, db)
            conversation = owned_conversation(db, conversation_id, user.id)
            return existing_turn(db, conversation, client_id)

    if settings.moderation_enabled and text:
        # A replay of an already accepted turn should work even during a provider outage.
        replay = await run_in_threadpool(find_replay)
        if replay is not None:
            response.status_code = 200
            return replay
        verdict = await run_in_threadpool(
            ContentModerator(settings).check_text, text, job_id=client_id
        )
        if verdict.decision in {"block", "review"}:
            raise HTTPException(422, "提示词未通过内容审核，请修改后重试")
        if verdict.error_code == "text_too_long":
            raise HTTPException(
                422, f"启用内容审核时，提示词不能超过 {settings.moderation_text_max_chars} 字"
            )
        if verdict.decision != "allow":
            raise HTTPException(503, "内容审核暂不可用，请稍后重试")

    explicit_base = context_options[0] if context_options is not None else None
    explicit_order = context_options[1] if context_options is not None else None
    decision = None
    merged_requirements = None
    effective_base = explicit_base
    job_prompt = text
    inherited_refs = ()

    if settings.intent_analysis_enabled and settings.generation_enabled:
        replay = await run_in_threadpool(find_replay)
        if replay is not None:
            response.status_code = 200
            return replay

        def read_state():
            with Session(engine) as db:
                conversation = owned_conversation(db, conversation_id, user_id)
                return load_turn_state(db, conversation, locked_base_id=explicit_base)

        recent_messages, pending, recent_outputs = await run_in_threadpool(read_state)
        if text:
            try:
                decision = await run_in_threadpool(
                    analyze,
                    settings,
                    message=text,
                    uploaded_image_count=len(images),
                    locked_base_id=explicit_base,
                    pending=pending,
                    recent_outputs=recent_outputs,
                    recent_messages=recent_messages,
                )
                effective_base, baseline = _resolve_baseline_requirements(
                    decision, pending, explicit_base, recent_outputs
                )
                merged_requirements = merge_requirements(baseline, decision.updates)
            except (IntentAnalysisError, ValueError) as error:
                logger.warning(
                    "intent analysis unavailable; using original generation: %s",
                    type(error).__name__,
                )
                decision = None
        elif images and pending is not None and pending.get("prompt"):
            # User supplied missing reference image(s) in direct response to a clarification turn.
            decision = analyze_image_followup(pending, explicit_base)
            merged_requirements = list(pending.get("draft_requirements") or ())
            effective_base = explicit_base or pending.get("base_attachment_id")

        if decision is not None and decision.resolved_pending and pending is not None:
            prior = (pending.get("prompt") or "").strip()
            job_prompt = f"{prior}\n{text}".strip() if prior and text else (prior or text)
            if explicit_order is None:
                inherited_refs = tuple(pending.get("reference_attachment_ids") or ())

    def persist():
        with transaction(engine) as db:
            current_user(request, db)
            if settings.generation_enabled:
                db.scalar(select(User).where(User.id == user_id).with_for_update())
            conversation = owned_conversation(db, conversation_id, user_id, lock=True)
            if decision is not None and (
                decision.intent == "chat" or decision.status == "needs_clarification"
            ):
                analysis_record = {
                    "intent": decision.intent,
                    "status": decision.status,
                    "resolved_pending": decision.resolved_pending,
                }
                if decision.status == "needs_clarification":
                    analysis_record.update(
                        {
                            "question": decision.question,
                            "prompt": job_prompt,
                            "base_attachment_id": effective_base,
                            "draft_requirements": merged_requirements or [],
                        }
                    )
                return save_analysis_turn(
                    db,
                    conversation,
                    text,
                    images,
                    client_id,
                    int(request.app.state.clock()),
                    reply_text=decision.question or decision.reply or "",
                    analysis=analysis_record,
                    inherited_reference_ids=inherited_refs,
                )
            resolved_context = (
                (effective_base, explicit_order)
                if (effective_base is not None or explicit_order is not None)
                else context_options
            )
            return save_turn(
                db,
                conversation,
                text,
                images,
                client_id,
                int(request.app.state.clock()),
                aspect_ratio,
                settings,
                resolution,
                generation_mode=generation_mode,
                context_options=resolved_context,
                job_prompt=job_prompt,
                analysis=(
                    {
                        "intent": decision.intent,
                        "status": decision.status,
                        "base_attachment_id": effective_base,
                        "updates": list(decision.updates),
                        "resolved_pending": decision.resolved_pending,
                    }
                    if decision is not None
                    else None
                ),
                requirements=merged_requirements,
                inherited_reference_ids=inherited_refs,
            )

    result, created = await run_in_threadpool(persist)
    response.status_code = 201 if created else 200
    return result


def analyze_image_followup(pending: dict, explicit_base: str | None):
    from app.chat.intent import IntentDecision

    return IntentDecision(
        intent=pending.get("intent") or "edit",
        status="ready",
        target_base_id=explicit_base or pending.get("base_attachment_id"),
        question=None,
        reply=None,
        updates=(),
        resolved_pending=True,
    )


@router.get("/attachments/{attachment_id}")
def get_attachment(attachment_id: str, request: Request):
    return attachment_response(attachment_id, request, preview=False)


@router.get("/attachments/{attachment_id}/preview")
def get_attachment_preview(attachment_id: str, request: Request):
    return attachment_response(attachment_id, request, preview=True)


def attachment_response(attachment_id: str, request: Request, *, preview: bool):
    with Session(request.app.state.engine) as db:
        user = current_user(request, db)
        image = db.scalar(
            select(ChatAttachment)
            .join(ChatMessage, ChatAttachment.message_id == ChatMessage.id)
            .join(Conversation, ChatMessage.conversation_id == Conversation.id)
            .where(ChatAttachment.id == attachment_id, Conversation.user_id == user.id)
        )
        if image is None:
            raise HTTPException(404, "图片不存在")
        # Only return cached bytes after current ownership/session verification.
        # Attachment IDs and their original bytes are immutable; variants version
        # their ETag separately. Neither binary column loads for a 304 response.
        variant = "preview-jpeg-v1" if preview else "original-v1"
        etag = f'"{image.id}-{variant}"'
        headers = {
            "Cache-Control": "private, no-cache, must-revalidate",
            "ETag": etag,
            "Vary": "Cookie",
            "X-Content-Type-Options": "nosniff",
        }
        matches = request.headers.get("if-none-match", "").split(",")
        if any(value.strip().removeprefix("W/") in {etag, "*"} for value in matches):
            return Response(status_code=304, headers=headers)
        data = (image.preview_data or make_preview(image.data)) if preview else image.data
        headers["Content-Disposition"] = (
            f'inline; filename="{image.id}-preview.jpg"'
            if preview
            else f'inline; filename="{image.id}.png"'
        )
        return Response(
            data,
            media_type="image/jpeg" if preview else image.mime_type,
            headers=headers,
        )


@router.get("/generation/jobs/{job_id}")
def get_job(job_id: str, request: Request, response: Response):
    with Session(request.app.state.engine) as db:
        user = current_user(request, db)
        row = db.execute(
            select_jobs()
            .join(Conversation)
            .where(GenerationJob.id == job_id, Conversation.user_id == user.id)
        ).one_or_none()
        if row is None:
            raise HTTPException(404, "任务不存在")
        response.headers["Cache-Control"] = "private, no-store"
        return job_view(*row)
