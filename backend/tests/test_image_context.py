import json
import sys
import threading
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_chat import new_chat, png_bytes
from test_generation import enabled

from app.chat import intent
from app.chat.pipeline import publish_result
from app.generation import edit_prompt, prompt_pe, worker
from app.models import GenerationJob, GenerationJobInput


def send_turn(client, chat, prompt="", *, base=None, files=None, order=None, key=None):
    data = {"text": prompt, "client_message_id": key or str(uuid4())}
    if base:
        data["base_attachment_id"] = base
    if order is not None:
        data["reference_order"] = json.dumps(order)
    return client.post(f"/api/conversations/{chat}/messages", data=data, files=files)


def finish(app, client, chat, response):
    assert response.status_code == 201, response.text
    turn = response.json()["messages"]
    output = publish_result(app.state.engine, turn[1]["job"]["id"], "结果", [png_bytes()])
    messages = client.get(f"/api/conversations/{chat}/messages").json()["messages"]
    image = next(message["attachments"][0] for message in messages if message["id"] == output)
    return image["id"], turn[1]["job"]["id"]


def fake_deepseek_response(payload):
    return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}]}


def test_branch_requirements_implicit_edit_and_create_isolation(setup_app, monkeypatch):
    app, client, chat = enabled(setup_app)
    settings = app.state.settings
    settings.intent_analysis_enabled = True
    settings.deepseek_api_key = "test-key"

    responses = iter(
        [
            # 1. Create root snow scene
            {
                "intent": "create",
                "status": "ready",
                "target_base_id": None,
                "question": None,
                "reply": None,
                "updates": [
                    {
                        "op": "add",
                        "id": "r_1",
                        "key": "scene",
                        "text": "雪夜街道",
                        "evidence": "雪夜街道",
                    },
                    {
                        "op": "add",
                        "id": "r_2",
                        "key": "sign",
                        "text": "招牌写北站",
                        "evidence": "招牌写北站",
                    },
                ],
                "resolved_pending": False,
            },
            # 2. Implicit edit (no base_attachment_id supplied by client) -> picks root
            None,
            # 3. Branch back to root explicitly -> only adds red lantern, no sunrise bleed
            {
                "intent": "edit",
                "status": "ready",
                "target_base_id": None,
                "question": None,
                "reply": None,
                "updates": [
                    {
                        "op": "add",
                        "id": "r_3",
                        "key": "lantern",
                        "text": "路边有红灯笼",
                        "evidence": "红灯笼",
                    }
                ],
                "resolved_pending": False,
            },
            # 4. Switch to a brand-new create in the same conversation -> clean slate
            {
                "intent": "create",
                "status": "ready",
                "target_base_id": None,
                "question": None,
                "reply": None,
                "updates": [
                    {
                        "op": "add",
                        "id": "r_1",
                        "key": "subject",
                        "text": "宇航员橘猫",
                        "evidence": "宇航员橘猫",
                    }
                ],
                "resolved_pending": False,
            },
        ]
    )
    root_holder = {}

    def fake_post(payload, key, timeout):
        item = next(responses)
        if item is None:
            state = json.loads(payload["messages"][1]["content"])
            assert state["recent_outputs"][0]["attachment_id"] == root_holder["id"]
            item = {
                "intent": "edit",
                "status": "ready",
                "target_base_id": root_holder["id"],
                "question": None,
                "reply": None,
                "updates": [
                    {
                        "op": "replace",
                        "id": "r_1",
                        "key": "scene",
                        "text": "日出街道",
                        "evidence": "天空改成日出",
                    }
                ],
                "resolved_pending": False,
            }
        return fake_deepseek_response(item)

    monkeypatch.setattr(intent, "_post", fake_post)

    root_img, root_job = finish(
        app, client, chat, send_turn(client, chat, "画一条雪夜街道，招牌写北站")
    )
    root_holder["id"] = root_img

    sunrise_img, sunrise_job = finish(app, client, chat, send_turn(client, chat, "把天空改成日出"))
    branch_resp = send_turn(client, chat, "路边加一盏红灯笼", base=root_img)
    branch_job = branch_resp.json()["messages"][1]["job"]["id"]

    other = new_chat(client)
    assert send_turn(client, other, "越权引用", base=sunrise_img).status_code == 404

    seen_prompts = []

    def generate_fn(settings, prompt, stop, *, references, **kwargs):
        seen_prompts.append((prompt, len(references)))
        return png_bytes()

    monkeypatch.setattr(worker, "generate", generate_fn)
    assert worker.run_one(app.state.engine, settings, threading.Event())
    assert len(seen_prompts) == 1
    branch_prompt, ref_count = seen_prompts[0]
    assert ref_count == 1
    assert (
        "雪夜街道" in branch_prompt
        and "招牌写北站" in branch_prompt
        and "路边有红灯笼" in branch_prompt
    )
    assert "日出街道" not in branch_prompt

    fresh_resp = send_turn(client, chat, "重新画一只宇航员橘猫")
    fresh_job = fresh_resp.json()["messages"][1]["job"]["id"]

    with Session(app.state.engine) as db:
        assert [r["text"] for r in db.get(GenerationJob, root_job).requirements] == [
            "雪夜街道",
            "招牌写北站",
        ]
        assert [r["text"] for r in db.get(GenerationJob, sunrise_job).requirements] == [
            "日出街道",
            "招牌写北站",
        ]
        assert [r["text"] for r in db.get(GenerationJob, branch_job).requirements] == [
            "雪夜街道",
            "招牌写北站",
            "路边有红灯笼",
        ]
        assert [r["text"] for r in db.get(GenerationJob, fresh_job).requirements] == ["宇航员橘猫"]

    assert client.delete(f"/api/conversations/{chat}").status_code == 204
    with Session(app.state.engine) as db:
        assert db.scalar(select(func.count()).select_from(GenerationJobInput)) == 0


def test_clarification_preserves_uploaded_reference_image_and_chat_skips_queue(
    setup_app, monkeypatch
):
    app, client, chat = enabled(setup_app)
    settings = app.state.settings
    settings.intent_analysis_enabled = True
    settings.deepseek_api_key = "test-key"

    queue = iter(
        [
            # 1. Chat turn -> assistant reply, no GenerationJob
            {
                "intent": "chat",
                "status": "ready",
                "target_base_id": None,
                "question": None,
                "reply": "支持 1:1、16:9、9:16、4:3 和 3:4 五种比例。",
                "updates": [],
                "resolved_pending": False,
            },
            # 2. Edit with uploaded reference image missing store name -> clarification
            {
                "intent": "edit",
                "status": "needs_clarification",
                "target_base_id": None,
                "question": "请提供要添加在右上角的具体店名文字。",
                "reply": None,
                "updates": [
                    {
                        "op": "add",
                        "id": "r_1",
                        "key": "sign",
                        "text": "右上角添加店名",
                        "evidence": "右上角加上我们店名",
                    }
                ],
                "resolved_pending": False,
            },
            # 3. Text-only follow-up resolves pending -> inherits reference image + updates r_1
            {
                "intent": "edit",
                "status": "ready",
                "target_base_id": None,
                "question": None,
                "reply": None,
                "updates": [
                    {
                        "op": "replace",
                        "id": "r_1",
                        "key": "sign",
                        "text": "右上角店名文字为『北站茶馆』",
                        "evidence": "北站茶馆",
                    }
                ],
                "resolved_pending": True,
            },
        ]
    )
    monkeypatch.setattr(intent, "_post", lambda *args: fake_deepseek_response(next(queue)))

    chat_turn = send_turn(client, chat, "你们支持哪些比例？")
    assert chat_turn.status_code == 201
    user_msg, reply_msg = chat_turn.json()["messages"]
    assert user_msg["intent"] == "chat" and reply_msg["role"] == "assistant"
    assert reply_msg["job"] is None

    ref_bytes = png_bytes()
    ask_turn = send_turn(
        client,
        chat,
        "右上角加上我们店名",
        files=[("files", ("shop.png", ref_bytes, "image/png"))],
    )
    assert ask_turn.status_code == 201
    ask_user, ask_reply = ask_turn.json()["messages"]
    assert ask_user["intent_status"] == "needs_clarification"
    assert ask_reply["role"] == "assistant" and "店名" in ask_reply["text"]
    uploaded_att_id = ask_user["attachments"][0]["id"]

    resolved = send_turn(client, chat, "店名叫北站茶馆")
    assert resolved.status_code == 201
    _, status_msg = resolved.json()["messages"]
    job_id = status_msg["job"]["id"]

    with Session(app.state.engine) as db:
        job = db.get(GenerationJob, job_id)
        assert job.original_prompt == "右上角加上我们店名\n店名叫北站茶馆"
        assert [item["text"] for item in job.requirements] == ["右上角店名文字为『北站茶馆』"]
        inputs = db.scalars(
            select(GenerationJobInput)
            .where(GenerationJobInput.job_id == job_id)
            .order_by(GenerationJobInput.position)
        ).all()
        assert [(row.attachment_id, row.role) for row in inputs] == [(uploaded_att_id, "reference")]


def test_edit_without_image_asks_for_upload_and_abandoning_pending_clears_state(
    setup_app, monkeypatch
):
    app, client, chat = enabled(setup_app)
    settings = app.state.settings
    settings.intent_analysis_enabled = True
    settings.deepseek_api_key = "test-key"

    queue = iter(
        [
            # Model mistakenly marks edit as ready when 0 images exist -> guarded into clarification
            {
                "intent": "edit",
                "status": "ready",
                "target_base_id": None,
                "question": None,
                "reply": None,
                "updates": [
                    {
                        "op": "add",
                        "id": "r_1",
                        "key": "bg",
                        "text": "背景换成海边",
                        "evidence": "背景换成海边",
                    }
                ],
                "resolved_pending": False,
            },
            # Next chat: abandon clarification by switching to create
            {
                "intent": "edit",
                "status": "needs_clarification",
                "target_base_id": None,
                "question": "请说明要改什么文字？",
                "reply": None,
                "updates": [
                    {
                        "op": "add",
                        "id": "r_1",
                        "key": "old",
                        "text": "旧草稿需求",
                        "evidence": "加字",
                    }
                ],
                "resolved_pending": False,
            },
            {
                "intent": "create",
                "status": "ready",
                "target_base_id": None,
                "question": None,
                "reply": None,
                "updates": [
                    {
                        "op": "add",
                        "id": "r_1",
                        "key": "cat",
                        "text": "草地上的白猫",
                        "evidence": "草地上的白猫",
                    }
                ],
                "resolved_pending": False,
            },
        ]
    )
    monkeypatch.setattr(intent, "_post", lambda *args: fake_deepseek_response(next(queue)))

    # 1. Edit with 0 images turns into clarification, then image-only upload resolves it
    ask = send_turn(client, chat, "把背景换成海边")
    assert ask.status_code == 201
    assert ask.json()["messages"][0]["intent_status"] == "needs_clarification"
    followup = send_turn(
        client, chat, "", files=[("files", ("subject.png", png_bytes(), "image/png"))]
    )
    assert followup.status_code == 201
    job_1 = followup.json()["messages"][1]["job"]["id"]

    # 2. Abandoning pending clarification neither leaks draft requirements nor reference images
    chat2 = new_chat(client)
    assert (
        send_turn(
            client, chat2, "帮我加字", files=[("files", ("old.png", png_bytes(), "image/png"))]
        ).status_code
        == 201
    )
    fresh = send_turn(client, chat2, "算了，重新画一只草地上的白猫")
    assert fresh.status_code == 201
    job_2 = fresh.json()["messages"][1]["job"]["id"]

    with Session(app.state.engine) as db:
        j1 = db.get(GenerationJob, job_1)
        assert j1.original_prompt == "把背景换成海边"
        assert [r["text"] for r in j1.requirements] == ["背景换成海边"]
        j2 = db.get(GenerationJob, job_2)
        assert j2.original_prompt == "算了，重新画一只草地上的白猫"
        assert [r["text"] for r in j2.requirements] == ["草地上的白猫"]
        assert (
            db.scalar(
                select(func.count())
                .select_from(GenerationJobInput)
                .where(GenerationJobInput.job_id == job_2)
            )
            == 0
        )


def test_ungrounded_evidence_falls_back_gracefully_and_pe_skips_re_extraction(
    setup_app, tmp_path, monkeypatch
):
    app, client, chat = enabled(setup_app)
    settings = app.state.settings
    settings.intent_analysis_enabled = True
    settings.deepseek_api_key = "test-key"
    monkeypatch.setattr(intent.time, "sleep", lambda *_: None)

    # Evidence not in message -> fails validation and degrades to normal job queueing
    monkeypatch.setattr(
        intent,
        "_post",
        lambda *args: fake_deepseek_response(
            {
                "intent": "create",
                "status": "ready",
                "target_base_id": None,
                "question": None,
                "reply": None,
                "updates": [
                    {
                        "op": "add",
                        "id": "r_1",
                        "key": "fake",
                        "text": "凭空编造",
                        "evidence": "不存在的原文",
                    }
                ],
                "resolved_pending": False,
            }
        ),
    )
    fallback_resp = send_turn(client, chat, "画一只白狐")
    assert fallback_resp.status_code == 201
    assert fallback_resp.json()["messages"][1]["job"]["status"] == "queued"

    # Precomputed requirements passed to prompt_pe CLI skip extract_checks
    req_file = tmp_path / "reqs.json"
    in_file = tmp_path / "in.txt"
    in_file.write_text("画两只红苹果", encoding="utf-8")
    req_file.write_text(json.dumps(["恰好两只红苹果"], ensure_ascii=False), encoding="utf-8")

    called_extract = []
    monkeypatch.setattr(prompt_pe, "extract_checks", lambda *a: called_extract.append(a))
    monkeypatch.setattr(prompt_pe, "expand", lambda root, p, reqs: f"{p} | {','.join(reqs)}")
    monkeypatch.setattr(
        sys, "argv", ["prompt_pe", str(tmp_path), str(in_file), "--requirements", str(req_file)]
    )
    captured = []
    monkeypatch.setattr("builtins.print", lambda s, **_: captured.append(json.loads(s)))
    prompt_pe.main()
    assert not called_extract
    assert captured[0]["caption"] == "画两只红苹果 | 恰好两只红苹果"

    # edit_prompt.build_content embeds Active Visual Requirements when present
    content = edit_prompt.build_content(
        "把天空改成日出", [png_bytes()], "1:1", requirements=("招牌写北站",)
    )
    assert "Active Visual Requirements" in content[-1]["text"]
    assert "- 招牌写北站" in content[-1]["text"]


def test_input_snapshot_for_upload_order_and_retry(setup_app):
    app, client, chat = enabled(setup_app)
    app.state.settings.context_enabled = True
    image, _ = finish(app, client, chat, send_turn(client, chat, "legacy render"))
    key = str(uuid4())
    files = [("files", (name, png_bytes(), "image/png")) for name in ("first.png", "second.png")]
    assert (
        send_turn(
            client, chat, "edit", base=image, files=files, order=[{"upload_index": 1}]
        ).status_code
        == 422
    )
    response = send_turn(
        client,
        chat,
        "edit",
        base=image,
        files=files,
        order=[{"upload_index": 1}, {"upload_index": 0}],
        key=key,
    )
    assert response.status_code == 201, response.text
    user, status = response.json()["messages"]
    job_id = status["job"]["id"]
    first, second = (item["id"] for item in user["attachments"])
    assert send_turn(client, chat, "retry", key=key).status_code == 200
    with Session(app.state.engine) as db:
        rows = db.scalars(
            select(GenerationJobInput)
            .where(GenerationJobInput.job_id == job_id)
            .order_by(GenerationJobInput.position)
        ).all()
        assert [(row.attachment_id, row.role) for row in rows] == [
            (image, "base"),
            (second, "reference"),
            (first, "reference"),
        ]
