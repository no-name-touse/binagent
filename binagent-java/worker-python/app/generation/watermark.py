"""Private adapter to zgb's TrustMark CLI; no Torch in the web environment."""

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.chat.images import MAX_OUTPUT_BYTES, validate_image
from app.generation.process import GenerationFailure, child_environment, run_process


@dataclass(frozen=True)
class WatermarkProof:
    watermark_id: str
    sha256: str

    def __post_init__(self):
        if (
            not re.fullmatch(r"[1-9][0-9]{0,18}", self.watermark_id)
            or int(self.watermark_id) >= 2**61
        ):
            raise ValueError("Watermark ID must be a nonzero 61-bit decimal string")
        if not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise ValueError("Expected lowercase SHA-256 of final image bytes")


def apply_watermark(settings, data, watermark_id, stop, *, expected_size=(4096, 4096)):
    # Validate reservation before starting expensive work.
    WatermarkProof(watermark_id, "0" * 64)
    if len(data) > MAX_OUTPUT_BYTES:
        raise GenerationFailure("模型返回图片过大，请联系管理员")
    work = settings.generation_work_dir.resolve()
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix="watermark-", dir=work) as folder:
        os.chmod(folder, 0o700)
        source, output = Path(folder) / "original.png", Path(folder) / "marked.png"
        source.write_bytes(data)
        result = run_process(
            [
                str(settings.watermark_python),
                str(settings.watermark_tool),
                "process",
                str(source),
                str(output),
                "--watermark-id",
                watermark_id,
            ],
            cwd=settings.watermark_tool.parent,
            env=child_environment(work, folder, cpu=True),
            timeout=settings.watermark_timeout_seconds,
            stop=stop,
            failure="图片水印处理失败，请重新发送或联系管理员",
            timeout_message="图片水印处理超时，请重新发送",
            capture=True,
        )
        try:
            metadata = json.loads(result)
            if (
                metadata["status"] != "ready"
                or metadata["watermark_verified"] is not True
                or metadata["watermark_id"] != watermark_id
                or metadata["format"] != "png"
                or (metadata["width"], metadata["height"]) != expected_size
            ):
                raise ValueError("Invalid watermark response")
            if not output.is_file() or output.is_symlink():
                raise ValueError("Missing watermark output")
            with output.open("rb") as file:
                marked = file.read(MAX_OUTPUT_BYTES + 1)
            validated = validate_image(
                marked, max_bytes=MAX_OUTPUT_BYTES, preserve_verified_png=True
            )
            if (validated.width, validated.height) != expected_size:
                raise ValueError("Watermark output size changed")
            digest = hashlib.sha256(marked).hexdigest()
            if metadata["output_sha256"] != digest:
                raise ValueError("Watermark output bytes changed")
            return marked, WatermarkProof(watermark_id, digest)
        except (KeyError, TypeError, ValueError):
            raise GenerationFailure("图片水印校验失败，请重新发送或联系管理员") from None
