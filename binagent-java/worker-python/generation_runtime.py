"""Adapted from BinAgent app.generation.worker; return the claimed ID even on handled failures."""
import logging
import os
import secrets
import signal
import threading
import time

from sqlalchemy import literal, select
from sqlalchemy.orm import Session

from app.chat.image_context import load_job_images
from app.chat.pipeline import lock_job, publish_result, set_job_state
from app.config import Settings
from app.db import build_engine, transaction
from app.generation.h3 import GenerationFailure, generate
from app.generation.options import dimensions
from app.generation.resident import ResidentFast, gpu_idle
from app.generation.watermark import apply_watermark
from app.models import GenerationJob
from tools.content_moderation.content_moderation import ContentModerator

logger = logging.getLogger("binagent.generation")


def claim_next(engine, *, watermark_enabled=False):
    with transaction(engine) as db:
        job_id = db.scalar(
            select(GenerationJob.id)
            .where(GenerationJob.status == literal("queued", literal_execute=True))
            .order_by(GenerationJob.created_at, GenerationJob.id)
            .limit(1)
        )
        if job_id is None:
            return None
        try:
            _, job = lock_job(db, job_id)
        except ValueError:
            return None
        if job.status != "queued":
            return None
        job.status = "processing"
        if watermark_enabled and job.watermark_id is None:
            job.watermark_id = str(secrets.randbelow(2**61 - 1) + 1)
        job.updated_at = int(time.time())
        return job.id, job.original_prompt, job.aspect_ratio


def recover_interrupted(engine):
    with Session(engine) as db:
        ids = list(
            db.scalars(
                select(GenerationJob.id).where(
                    GenerationJob.status == literal("processing", literal_execute=True)
                )
            )
        )
    for job_id in ids:
        try:
            set_job_state(
                engine, job_id, "failed", error_message="生成服务已重启，本次任务中断，请重新发送"
            )
        except ValueError:
            pass  # Deleted while recovering.


def _format_with_requirements(prompt: str, requirements: tuple[str, ...]) -> str:
    if not requirements:
        return prompt
    bullets = "\n".join(f"- {item}" for item in requirements)
    return f"{prompt}\n\n当前有效画面需求：\n{bullets}"


def run_one(engine, settings, stop, *, resident=None):
    if settings.generation_paused or stop.is_set():
        return False
    claimed = claim_next(engine, watermark_enabled=settings.watermark_enabled)
    if claimed is None:
        return False
    job_id, prompt, ratio = claimed
    original = prompt
    logger.info("job=%s processing", job_id)
    started = time.monotonic()
    try:
        with Session(engine) as db:
            job = db.get(GenerationJob, job_id)
            if job is None:
                raise ValueError("Job deleted during generation")
            watermark_id = job.watermark_id
            width, height = dimensions(ratio, job.resolution)
            mode = job.generation_mode
            raw_reqs = job.requirements
            requirements = (
                tuple(
                    item["text"] for item in raw_reqs if isinstance(item, dict) and item.get("text")
                )
                if raw_reqs is not None
                else None
            )
            references = load_job_images(db, job)
        use_resident = resident is not None and mode == "fast" and not references
        needs_gpu_for_pe = settings.prompt_pe_enabled and not references
        if resident is not None and (not use_resident or needs_gpu_for_pe):
            resident.prepare("normal", width, height, stop)
        moderator = ContentModerator(settings) if settings.moderation_enabled else None
        candidate = prompt
        if settings.prompt_pe_enabled:
            from app.generation.edit_prompt import enhance as enhance_edit
            from app.generation.prompt_pe import enhance
            try:
                if references:
                    edit_kwargs = {"requirements": requirements} if requirements else {}
                    candidate = enhance_edit(
                        settings,
                        prompt,
                        stop,
                        references=references,
                        aspect_ratio=ratio,
                        **edit_kwargs,
                    )
                else:
                    pe_kwargs = {"requirements": requirements} if requirements is not None else {}
                    candidate = enhance(settings, prompt, stop, **pe_kwargs)
            except (GenerationFailure, OSError) as error:
                if stop.is_set():
                    raise GenerationFailure("生成服务已重启，本次任务中断，请重新发送") from None
                if references:
                    raise GenerationFailure("图像编辑提示词增强失败，请稍后重试") from error
                logger.warning(
                    "job=%s prompt_enhancement_fallback reason=%s",
                    job_id,
                    str(error) if isinstance(error, GenerationFailure) else "process",
                )
                if requirements:
                    candidate = _format_with_requirements(prompt, requirements)
        elif requirements:
            candidate = _format_with_requirements(prompt, requirements)

        if candidate != original:
            if moderator is not None:
                if len(candidate) > settings.moderation_text_max_chars:
                    if references:
                        raise GenerationFailure("增强后的编辑提示词超出审核长度，请简化描述后重试")
                    logger.info(
                        "job=%s prompt_enhancement_fallback reason=moderation_length", job_id
                    )
                    candidate = original
                else:
                    verdict = moderator.check_text(candidate, job_id=job_id)
                    if verdict.decision in {"block", "review"}:
                        raise GenerationFailure("增强后的提示词未通过内容审核，请调整描述后重试")
                    if verdict.decision != "allow":
                        raise GenerationFailure("提示词审核暂不可用，请稍后重新发送")
            if candidate != original:
                set_job_state(engine, job_id, "processing", enhanced_prompt=candidate)
                prompt = candidate
                logger.info("job=%s prompt_prepared", job_id)

        if stop.is_set():
            raise GenerationFailure("生成服务已重启，本次任务中断，请重新发送")
        if use_resident:
            image = resident.generate(prompt, stop, width=width, height=height)
        else:
            image = generate(
                settings, prompt, stop, references=references, width=width, height=height, mode=mode
            )
        if moderator is not None and settings.moderation_image_enabled:
            verdict = moderator.check_generated_png(image, job_id=job_id)
            if verdict.decision in {"block", "review"}:
                raise GenerationFailure("生成图片未通过内容审核，请调整描述后重试")
            if verdict.decision != "allow":
                raise GenerationFailure("图片内容审核暂不可用，请稍后重新发送")
            if stop.is_set():
                raise GenerationFailure("生成服务已重启，本次任务中断，请重新发送")
        proof = None
        if settings.watermark_enabled or watermark_id is not None:
            image, proof = apply_watermark(
                settings, image, watermark_id, stop, expected_size=(width, height)
            )
        publish_result(engine, job_id, "图片已生成", [image], watermark=proof)
        logger.info("job=%s succeeded elapsed=%.1fs", job_id, time.monotonic() - started)
    except Exception as error:  # noqa: BLE001 - isolate jobs; never expose provider exceptions
        safe = (
            str(error)
            if isinstance(error, GenerationFailure)
            else "生成失败，请重新发送或联系管理员"
        )
        logger.warning("job=%s failed type=%s", job_id, type(error).__name__)
        try:
            set_job_state(engine, job_id, "failed", error_message=safe)
        except ValueError:
            pass  # Conversation deleted during generation: never recreate it.
    return job_id


def main():
    import fcntl

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = Settings()
    if not settings.database_url.startswith("postgresql"):
        raise SystemExit("Set DATABASE_URL to the same PostgreSQL database as Java")
    if not settings.generation_enabled:
        raise SystemExit("Set GENERATION_ENABLED=true to run the H3 worker")
    for path in (settings.h3_python, settings.h3_repo, settings.h3_model_dir):
        if not path.is_absolute() or not path.exists():
            raise SystemExit("H3 executable, repository and model paths must exist and be absolute")
    if settings.watermark_enabled and (
        not settings.watermark_python.is_file() or not settings.watermark_tool.is_file()
    ):
        raise SystemExit("Watermark Python environment and tool must be prepared first")
    work = settings.generation_work_dir.resolve()
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    with (work / "worker.lock").open("a") as lock:
        os.chmod(lock.name, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another generation worker owns this data directory") from None
        engine = build_engine(settings.database_url)
        resident = ResidentFast(settings) if settings.h3_fast_resident else None
        try:
            recover_interrupted(engine)
            logger.info(
                "worker ready; paused=%s; waiting for generation requests",
                settings.generation_paused,
            )
            from mq_worker import serve

            def process():
                if resident is not None:
                    resident.expire()
                if not gpu_idle(resident):
                    return None
                return run_one(engine, settings, stop, resident=resident)

            def snapshot(job_id):
                with Session(engine) as db:
                    return db.scalar(select(GenerationJob.status).where(GenerationJob.id == job_id))

            serve(process, snapshot, stop)
        finally:
            if resident is not None:
                resident.close()
            engine.dispose()


if __name__ == "__main__":
    main()
