"""Run the pinned H3 CLI with private reference files and bounded output sizes."""

import io
import os
import tempfile
import threading
from pathlib import Path

from PIL import Image

from app.chat.images import MAX_OUTPUT_BYTES
from app.generation.process import GenerationFailure, child_environment, run_process


def generate(
    settings,
    prompt: str,
    stop: threading.Event,
    *,
    references=(),
    width=4096,
    height=4096,
    mode="normal",
) -> bytes:
    from app.generation.options import RATIOS, RESOLUTIONS, dimensions

    if (width, height) not in {
        dimensions(ratio, size) for ratio in RATIOS for size in RESOLUTIONS
    } or len(references) > 4:
        raise GenerationFailure("不支持的图片参数")
    repo = settings.h3_repo
    flags = []
    if mode == "fast":
        if not settings.fast_generation_available:
            raise GenerationFailure("Fast 模式暂不可用，请选择正常模式")
        repo = settings.h3_fast_repo
        flags = [
            "--nvfp4-checkpoint",
            str(settings.h3_nvfp4_checkpoint),
            "--cuda-home",
            str(settings.h3_fast_cuda_home),
        ]
    elif mode != "normal":
        raise GenerationFailure("不支持的生图模式")
    work = settings.generation_work_dir.resolve()
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix="h3-", dir=work) as directory:
        os.chmod(directory, 0o700)
        output = Path(directory) / "result.png"
        args = [
            str(settings.h3_python),
            "-m",
            "h3_engine",
            "generate",
            "--model-dir",
            str(settings.h3_model_dir),
            "--prompt",
            prompt,
            "--output",
            str(output),
            "--width",
            str(width),
            "--height",
            str(height),
            *flags,
        ]
        for index, reference in enumerate(references):
            path = Path(directory) / f"reference-{index}.png"
            path.write_bytes(reference)
            path.chmod(0o600)
            args.extend(["--reference", str(path)])
        environment = child_environment(work, directory)
        if mode == "fast":
            environment["FLASHINFER_WORKSPACE_BASE"] = str(work / "cache/flashinfer")
        run_process(
            args,
            cwd=repo,
            env=environment,
            timeout=settings.generation_timeout_seconds,
            stop=stop,
            failure="模型生成失败，请稍后重试或联系管理员",
            timeout_message="生成超时，请稍后重新发送",
        )
        return read_image(output, width, height)


def read_image(output: Path, width: int, height: int) -> bytes:
    if not output.is_file() or output.is_symlink():
        raise GenerationFailure("模型未返回有效图片，请重新发送")
    with output.open("rb") as image:
        data = image.read(MAX_OUTPUT_BYTES + 1)
    if len(data) > MAX_OUTPUT_BYTES:
        raise GenerationFailure("模型返回图片过大，请联系管理员")
    with Image.open(io.BytesIO(data)) as image:
        if image.format != "PNG" or image.size != (width, height):
            raise GenerationFailure("模型返回的图片与请求尺寸或 PNG 格式不符，请联系管理员")
        image.load()
    return data
