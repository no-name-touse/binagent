"""Manage a single H3 JSONL session in the queue worker."""

import json
import logging
import os
import queue
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from app.generation.h3 import read_image
from app.generation.process import GenerationFailure, child_environment, terminate_group

logger = logging.getLogger("binagent.generation")
IDLE_SECONDS = 120
MAX_REQUESTS = 32
MAX_LINE = 65536
GPU_RELEASE_SECONDS = 30


def gpu_idle(resident=None):
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        pids = [int(line.strip()) for line in result.stdout.splitlines() if line.strip()]
        return all(resident is not None and resident.owns_gpu_pid(pid) for pid in pids)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def wait_for_gpu(stop):
    deadline = time.monotonic() + GPU_RELEASE_SECONDS
    while not stop.is_set():
        if gpu_idle():
            return
        if time.monotonic() >= deadline:
            raise GenerationFailure("GPU 暂时被占用，请稍后重试")
        stop.wait(0.5)
    raise GenerationFailure("生成服务已重启，本次任务中断，请重新发送")


def read_events(stdout, events):
    try:
        while line := stdout.readline(MAX_LINE + 1):
            if len(line) > MAX_LINE:
                break
            if line.startswith(b"@@H3 "):
                events.put_nowait(json.loads(line[5:]))
    except (OSError, ValueError, queue.Full):
        pass
    finally:
        try:
            events.put_nowait(None)
        except queue.Full:
            pass


class ResidentFast:
    def __init__(self, settings):
        self.settings = settings
        self.process = None
        self.directory = None
        self.reader = None
        self.events = None
        self.size = None
        self.index = 0
        self.last_result = 0.0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self.process is None:
            return
        # Stop the whole CLI process group, including encoder and renderer.
        terminate_group(self.process)
        self.process.stdin.close()
        self.reader.join(timeout=2)
        self.process.stdout.close()
        self.directory.cleanup()
        self.process = None
        self.directory = None
        self.reader = None
        self.events = None

    def expire(self):
        if self.process is not None and (
            self.process.poll() is not None or time.monotonic() - self.last_result >= IDLE_SECONDS
        ):
            self.close()

    def prepare(self, mode, width, height, stop):
        self.expire()
        if self.process is not None and (
            mode != "fast" or self.size != (width, height) or self.index >= MAX_REQUESTS
        ):
            self.close()
        if self.process is None:
            wait_for_gpu(stop)

    def owns_gpu_pid(self, pid):
        if self.process is None or os.name != "posix":
            return False
        try:
            return os.getpgid(pid) == self.process.pid
        except ProcessLookupError:
            return False

    def _start(self, width, height):
        settings = self.settings
        work = settings.generation_work_dir.resolve()
        work.mkdir(parents=True, exist_ok=True, mode=0o700)
        directory = tempfile.TemporaryDirectory(prefix="fast-", dir=work)
        environment = child_environment(work, directory.name)
        environment["FLASHINFER_WORKSPACE_BASE"] = str(work / "cache/flashinfer")
        command = [
            str(settings.h3_python),
            "-m",
            "h3_engine",
            "batch",
            "--model-dir",
            str(settings.h3_model_dir),
            "--nvfp4-checkpoint",
            str(settings.h3_nvfp4_checkpoint),
            "--cuda-home",
            str(settings.h3_fast_cuda_home),
            "--encoder-resident-layers",
            "0",
            "--requests",
            "-",
            "--width",
            str(width),
            "--height",
            str(height),
        ]
        try:
            self.process = subprocess.Popen(
                command,
                cwd=settings.h3_fast_repo,
                env=environment,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                start_new_session=os.name == "posix",
            )
        except BaseException:
            directory.cleanup()
            raise
        self.directory = directory
        self.size = (width, height)
        self.index = 0
        self.events = queue.Queue(maxsize=4)
        self.reader = threading.Thread(
            target=read_events, args=(self.process.stdout, self.events), daemon=True
        )
        self.reader.start()

    def generate(self, prompt, stop, *, width, height):
        if not self.settings.fast_generation_available:
            self.close()
            raise GenerationFailure("Fast 模式暂不可用，请选择正常模式")
        try:
            self.prepare("fast", width, height, stop)
            if stop.is_set():
                raise GenerationFailure("生成服务已重启，本次任务中断，请重新发送")
            if self.process is None:
                self._start(width, height)
            self.index += 1
            output = Path(self.directory.name) / f"result-{self.index}.png"
            request = json.dumps({"prompt": prompt, "output": str(output)})
            self.process.stdin.write(request.encode("utf-8") + b"\n")
            self.process.stdin.flush()
            deadline = time.monotonic() + self.settings.generation_timeout_seconds
            while True:
                if stop.is_set():
                    raise GenerationFailure("生成服务已重启，本次任务中断，请重新发送")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise GenerationFailure("生成超时，请稍后重新发送")
                try:
                    result = self.events.get(timeout=min(remaining, 0.2))
                    break
                except queue.Empty:
                    continue
            if (
                not isinstance(result, dict)
                or result.get("event") != "result"
                or result.get("index") != self.index
                or result.get("output") != str(output)
            ):
                raise GenerationFailure("Fast 模式生成失败，请稍后重试")
            image = read_image(output, width, height)
            output.unlink()
            self.last_result = time.monotonic()
            elapsed = result.get("total_seconds")
            if isinstance(elapsed, (int, float)):
                logger.info("Fast request index=%d seconds=%.2f", self.index, elapsed)
            return image
        except Exception:
            self.close()
            raise
