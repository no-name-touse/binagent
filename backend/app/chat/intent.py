"""Use DeepSeek for bounded intent, base-image selection, and atomic requirement updates."""

import json
import time
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

INTENTS = {"create", "edit", "chat"}
STATUSES = {"ready", "needs_clarification"}
OPS = {"add", "replace", "remove"}
MAX_REQUIREMENTS = 30

SYSTEM_PROMPT = """
You are the request router for an image-generation studio.
Return only one JSON object with exact keys:
intent, status, target_base_id, question, reply, updates, resolved_pending.

1. intent must be one of create, edit, chat:
- create: generate a brand-new standalone image (do not inherit old image requirements)
- edit: modify a previously generated image in recent_outputs, or edit supplied reference images
- chat: answer questions or converse without generating an image

2. target_base_id:
- When locked_base_id is provided and intent is edit, set target_base_id to locked_base_id.
- When intent is edit and modifying a generated image from recent_outputs, set target_base_id to
  that item's attachment_id (default to the latest item if the user refers to the previous image).
- When intent is edit on newly uploaded reference image(s) only, set target_base_id to null.
- When intent is create or chat, target_base_id must be null.

3. status must be ready or needs_clarification:
- Use needs_clarification only when a missing literal fact (e.g. unspecified store name), an
  ambiguous target among multiple images, or a missing source image for edit (uploaded_image_count
  is 0 and recent_outputs is empty) prevents reliable execution.
- Do not ask about optional style, lighting, or artistic details.

4. resolved_pending:
- Set true ONLY when pending is present and current_message answers or continues pending.
- Set false when pending is null or when the user switches to a new topic/request.

5. updates is an array of atomic visual requirement changes grounded in current_message:
{"op":"add|replace|remove", "id":"existing id or null", "key":"short stable field key",
 "text":"one explicit visual requirement or null", "evidence":"exact substring from current_message"}
- Determine the active baseline requirements first:
  * If resolved_pending is true: use pending.draft_requirements (or target_base_id's requirements
    if pending had no base and current_message selects target_base_id).
  * Else if intent is edit and target_base_id is set: use that output's requirements.
  * Else (create or standalone reference edit): baseline is [].
- Use replace/remove ONLY with an id from that baseline. For create, only op="add" is allowed unless
  resolved_pending is true.
- Preserve explicit counts, positions, negations, styles, and verbatim on-image text.
- Do not invent facts: evidence must appear verbatim in current_message.
- For chat, updates must be [].
- question: concise Chinese question when status is needs_clarification, else null.
- reply: concise Chinese answer when intent is chat and status is ready, else null.
""".strip()


@dataclass(frozen=True)
class IntentDecision:
    intent: str
    status: str
    target_base_id: str | None
    question: str | None
    reply: str | None
    updates: tuple[dict, ...]
    resolved_pending: bool


class IntentAnalysisError(ValueError):
    pass


def _post(payload, key, timeout):
    request = Request(
        "https://api.deepseek.com/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    with build_opener(HTTPRedirectHandler()).open(request, timeout=timeout) as response:
        return json.loads(response.read(262144))


def _parse(
    value,
    current_text,
    *,
    locked_base_id=None,
    valid_base_ids=frozenset(),
    has_pending=False,
    uploaded_image_count=0,
    pending_has_images=False,
):
    expected = {
        "intent",
        "status",
        "target_base_id",
        "question",
        "reply",
        "updates",
        "resolved_pending",
    }
    if not isinstance(value, dict) or set(value) != expected:
        raise IntentAnalysisError("invalid intent response shape")
    intent, status = value["intent"], value["status"]
    if intent not in INTENTS or status not in STATUSES:
        raise IntentAnalysisError("invalid intent or status")
    resolved_pending = value["resolved_pending"]
    if not isinstance(resolved_pending, bool) or (resolved_pending and not has_pending):
        raise IntentAnalysisError("invalid resolved_pending flag")
    target_base_id = value["target_base_id"]
    if target_base_id is not None and not isinstance(target_base_id, str):
        raise IntentAnalysisError("invalid target_base_id")
    if intent in {"create", "chat"}:
        if target_base_id is not None:
            raise IntentAnalysisError("non-edit intent cannot select base image")
    elif locked_base_id is not None:
        target_base_id = locked_base_id
    elif target_base_id is not None and target_base_id not in valid_base_ids:
        raise IntentAnalysisError("target_base_id not in conversation outputs")

    question, reply = value["question"], value["reply"]
    if question is not None and (
        not isinstance(question, str) or not 0 < len(question.strip()) <= 600
    ):
        raise IntentAnalysisError("invalid clarification question")
    if reply is not None and (not isinstance(reply, str) or not 0 < len(reply.strip()) <= 2000):
        raise IntentAnalysisError("invalid chat reply")
    updates = value["updates"]
    if not isinstance(updates, list) or len(updates) > MAX_REQUIREMENTS:
        raise IntentAnalysisError("invalid requirement updates")
    checked = []
    for update in updates:
        if not isinstance(update, dict) or set(update) != {"op", "id", "key", "text", "evidence"}:
            raise IntentAnalysisError("invalid requirement update shape")
        op = update["op"]
        if op not in OPS:
            raise IntentAnalysisError("invalid requirement operation")
        if intent == "create" and not resolved_pending and op != "add":
            raise IntentAnalysisError("fresh create can only add requirements")
        item_id = update["id"]
        if item_id is not None and (not isinstance(item_id, str) or not item_id.strip()):
            raise IntentAnalysisError("invalid requirement id")
        if not isinstance(update["key"], str) or not 0 < len(update["key"].strip()) <= 64:
            raise IntentAnalysisError("invalid requirement key")
        text = update["text"]
        if op in {"add", "replace"}:
            if not isinstance(text, str) or not 0 < len(text.strip()) <= 400:
                raise IntentAnalysisError("add/replace requires requirement text")
            clean_text = text.strip()
        else:
            if text is not None and (not isinstance(text, str) or len(text) > 400):
                raise IntentAnalysisError("invalid remove requirement text")
            clean_text = None
        evidence = update["evidence"]
        if not isinstance(evidence, str) or not evidence.strip() or evidence not in current_text:
            raise IntentAnalysisError("requirement evidence is not grounded")
        checked.append(
            {
                "op": op,
                "id": item_id.strip() if item_id else None,
                "key": update["key"].strip(),
                "text": clean_text,
                "evidence": evidence,
            }
        )
    if intent == "chat" and checked:
        raise IntentAnalysisError("chat cannot update image requirements")

    # Guard against queuing an edit job with zero images (no base and no uploaded references).
    has_any_image = (
        target_base_id is not None
        or uploaded_image_count > 0
        or (resolved_pending and pending_has_images)
    )
    if intent == "edit" and status == "ready" and not has_any_image:
        status = "needs_clarification"
        question = question or "请上传需要修改的图片，或说明希望重新创作的画面内容。"

    if status == "needs_clarification" and not (question and question.strip()):
        raise IntentAnalysisError("clarification requires a question")
    if intent == "chat" and status == "ready" and not (reply and reply.strip()):
        raise IntentAnalysisError("chat requires a reply")
    return IntentDecision(
        intent=intent,
        status=status,
        target_base_id=target_base_id,
        question=question.strip() if question else None,
        reply=reply.strip() if reply else None,
        updates=tuple(checked),
        resolved_pending=resolved_pending,
    )


def analyze(
    settings,
    *,
    message: str,
    uploaded_image_count: int = 0,
    locked_base_id: str | None = None,
    pending: dict | None = None,
    recent_outputs: tuple[dict, ...] = (),
    recent_messages: tuple[dict, ...] = (),
) -> IntentDecision:
    key = settings.deepseek_api_key
    if not key:
        raise IntentAnalysisError("deepseek_key_missing")
    valid_base_ids = {item["attachment_id"] for item in recent_outputs}
    if locked_base_id:
        valid_base_ids.add(locked_base_id)
    pending_view = (
        {
            "intent": pending["intent"],
            "question": pending["question"],
            "prompt": pending["prompt"],
            "base_attachment_id": pending["base_attachment_id"],
            "draft_requirements": pending["draft_requirements"],
            "has_reference_images": bool(pending["reference_attachment_ids"]),
        }
        if pending is not None
        else None
    )
    state = {
        "current_message": message,
        "uploaded_image_count": uploaded_image_count,
        "locked_base_id": locked_base_id,
        "pending": pending_view,
        "recent_outputs": list(recent_outputs),
        "recent_messages": list(recent_messages)[-6:],
    }
    payload = {
        "model": settings.intent_model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(state, ensure_ascii=False)},
        ],
        "temperature": 0,
        "max_tokens": 4096,
        "response_format": {"type": "json_object"},
    }
    pending_has_images = pending is not None and bool(
        pending.get("base_attachment_id") or pending.get("reference_attachment_ids")
    )
    last = None
    for attempt in range(3):
        try:
            response = _post(payload, key, settings.intent_timeout_seconds)
            (choice,) = response["choices"]
            if choice["finish_reason"] != "stop":
                raise IntentAnalysisError("incomplete intent response")
            return _parse(
                json.loads(choice["message"]["content"]),
                message,
                locked_base_id=locked_base_id,
                valid_base_ids=valid_base_ids,
                has_pending=pending is not None,
                uploaded_image_count=uploaded_image_count,
                pending_has_images=pending_has_images,
            )
        except (
            HTTPError,
            URLError,
            TimeoutError,
            OSError,
            KeyError,
            TypeError,
            json.JSONDecodeError,
            IntentAnalysisError,
        ) as error:
            last = error
            if isinstance(error, IntentAnalysisError) and str(error) == "deepseek_key_missing":
                break
            if attempt < 2:
                time.sleep(2**attempt)
    raise IntentAnalysisError("intent_analysis_failed") from last


def _next_requirement_id(existing_ids: set[str]) -> str:
    index = 1
    while f"r_{index}" in existing_ids:
        index += 1
    return f"r_{index}"


def merge_requirements(existing, updates) -> list[dict]:
    result = [dict(item) for item in (existing or ())]
    by_id = {item["id"]: idx for idx, item in enumerate(result) if item.get("id")}
    for update in updates:
        op, item_id = update["op"], update["id"]
        if op == "add":
            new_id = (
                item_id if item_id and item_id not in by_id else _next_requirement_id(set(by_id))
            )
            item = {
                "id": new_id,
                "key": update["key"],
                "text": update["text"],
                "evidence": update["evidence"],
            }
            by_id[new_id] = len(result)
            result.append(item)
        elif item_id not in by_id:
            raise IntentAnalysisError("requirement target not found")
        elif op == "remove":
            result.pop(by_id[item_id])
            by_id = {item["id"]: idx for idx, item in enumerate(result) if item.get("id")}
        else:
            idx = by_id[item_id]
            result[idx] = {
                "id": item_id,
                "key": update["key"],
                "text": update["text"],
                "evidence": update["evidence"],
            }
    if len(result) > MAX_REQUIREMENTS:
        raise IntentAnalysisError("too many active requirements")
    return result
