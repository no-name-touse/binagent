"""Reference-conditioned H3 editing prompts using the evaluated official template."""

import base64
import io
import json
import math
import os
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import build_opener

from PIL import Image

from app.generation.process import GenerationFailure, child_environment, run_process
from app.generation.prompt_pe import NoRedirect, post


def enhance(settings, prompt, stop, *, references, aspect_ratio, requirements=()):
    if not settings.deepseek_api_key:
        raise GenerationFailure("图像编辑需要配置 DeepSeek 密钥，请联系管理员")
    if not prompt.strip() or not 1 <= len(references) <= 4:
        raise GenerationFailure("请提供编辑说明和 1–4 张参考图片")
    work = settings.generation_work_dir.resolve()
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix="edit-pe-", dir=work) as directory:
        path = Path(directory) / "request.json"
        content = build_content(prompt, references, aspect_ratio, requirements=requirements)
        path.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        path.chmod(0o600)
        env = child_environment(work, directory, cpu=True)
        env["DEEPSEEK_API_KEY"] = settings.deepseek_api_key
        output = run_process(
            [sys.executable, "-m", "app.generation.edit_prompt", str(path)],
            cwd=Path(__file__).absolute().parents[2],
            env=env,
            timeout=750,  # Three bounded API attempts; cancellation kills the child immediately.
            stop=stop,
            failure="图像编辑提示词增强失败，请稍后重试",
            timeout_message="图像编辑提示词增强超时，请稍后重试",
            capture=True,
        )
    try:
        result = json.loads(output)
        caption = result["expanded_caption"]
        if (
            set(result) != {"expanded_caption", "target_aspect_ratio"}
            or result["target_aspect_ratio"] != aspect_ratio
            or not isinstance(caption, str)
            or not 0 < len(caption.strip()) <= 12000
            or "\0" in caption
        ):
            raise ValueError("Invalid editing caption")
        return caption
    except (KeyError, TypeError, ValueError) as error:
        raise GenerationFailure("图像编辑提示词增强结果无效，请稍后重试") from error


def build_content(prompt, references, aspect_ratio, *, requirements=()):
    content = [
        {
            "type": "text",
            "text": Path(__file__).with_name("edit_task_prompt.txt").read_text("utf-8"),
        },
        {
            "type": "text",
            "text": f"Reference Image Count:\n{len(references)} input image(s), "
            f"labeled <Picture 1> through <Picture {len(references)}>.",
        },
    ]
    for index, data in enumerate(references, 1):
        with Image.open(io.BytesIO(data)) as image:
            divisor = math.gcd(image.width, image.height)
            ratio = f"{image.width // divisor}:{image.height // divisor}"
        content.extend(
            [
                {
                    "type": "text",
                    "text": f"Reference Media:\n- <Picture {index}> [aspect_ratio {ratio}]",
                },
                {
                    "type": "image_url",
                    "image_url": {
                        "url": "data:image/png;base64," + base64.b64encode(data).decode()
                    },
                },
            ]
        )
    req_section = (
        "\n\nActive Visual Requirements (preserve unless changed by the instruction above):\n"
        + "\n".join(f"- {item}" for item in requirements)
        if requirements
        else ""
    )
    content.append(
        {
            "type": "text",
            "text": "\nUser Editing Instruction (JSON string):\n"
            + json.dumps(prompt, ensure_ascii=False)
            + req_section
            + f"\n\nUser Aspect Ratio Selection:\n{aspect_ratio}\n\n"
            "Apply the instructions above to the supplied inputs and reference images. "
            "Output only the required two-field JSON object.",
        }
    )
    return content


def main():
    content = json.loads(Path(sys.argv[1]).read_text("utf-8"))
    body = {
        "model": "deepseek-flash",
        "messages": [
            {"role": "system", "content": "Return a JSON object matching the requested schema."},
            {"role": "user", "content": content},
        ],
        "temperature": 0,
        "max_tokens": 16384,
        "response_format": {"type": "json_object"},
    }
    key = os.environ.pop("DEEPSEEK_API_KEY")
    opener = build_opener(NoRedirect()).open
    for attempt in range(3):
        try:
            response = post(
                opener, "https://api.deepseek.com/chat/completions", body, key=key, timeout=240
            )
            break
        except HTTPError as error:
            if attempt == 2 or error.code not in {408, 409, 429} and error.code < 500:
                raise
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
        time.sleep(2**attempt)
    (choice,) = response["choices"]
    if choice["finish_reason"] != "stop":
        raise ValueError("Incomplete editing expansion")
    result = json.loads(choice["message"]["content"])
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
