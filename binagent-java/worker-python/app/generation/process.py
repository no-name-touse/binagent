"""Bounded, cancellable subprocesses for trusted local model tools."""

import os
import signal
import subprocess
import threading
import time


class GenerationFailure(Exception):
    """Only safe, predefined user-facing messages belong in this exception."""


def child_environment(work, directory, *, cpu=False):
    allowed = {
        "PATH",
        "HOME",
        "USER",
        "SYSTEMROOT",
        "WINDIR",
        "LD_LIBRARY_PATH",
        "CUDA_HOME",
        "CUDA_VISIBLE_DEVICES",
        "CONDA_PREFIX",
    }
    env = {key: value for key, value in os.environ.items() if key in allowed}
    env.update(
        TMPDIR=str(directory),
        TMP=str(directory),
        TEMP=str(directory),
        HF_HUB_OFFLINE="1",
        OMP_NUM_THREADS="4" if cpu else "8",
        MKL_NUM_THREADS="4" if cpu else "8",
        PYTHONUNBUFFERED="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONUTF8="1",
        XDG_CACHE_HOME=str(work / "cache"),
        HF_HOME=str(work / "cache/huggingface"),
        TORCH_HOME=str(work / "cache/torch"),
        TRITON_CACHE_DIR=str(work / "cache/triton"),
        VLLM_CACHE_ROOT=str(work / "cache/vllm"),
        CUDA_CACHE_PATH=str(work / "cache/cuda"),
    )
    if cpu:
        env["CUDA_VISIBLE_DEVICES"] = ""
        env["C2PA_ENABLED"] = "false"
    return env


def terminate_group(process):
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    elif process.poll() is None:
        process.kill()
    process.wait(timeout=10)


def run_process(args, *, cwd, env, timeout, stop, failure, timeout_message, capture=False):
    if stop.is_set():
        raise GenerationFailure("生成服务已重启，本次任务中断，请重新发送")
    process = subprocess.Popen(
        args,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=os.name == "posix",
    )
    output = bytearray()
    overflow = threading.Event()

    def drain(pipe, retain):
        while chunk := pipe.read(4096):
            if retain:
                if len(output) + len(chunk) <= 65536:
                    output.extend(chunk)
                else:
                    overflow.set()

    readers = [
        threading.Thread(target=drain, args=(pipe, retain), daemon=True)
        for pipe, retain in ((process.stdout, capture), (process.stderr, False))
    ]
    for reader in readers:
        reader.start()
    deadline = time.monotonic() + timeout
    try:
        while process.poll() is None:
            if stop.wait(0.2):
                raise GenerationFailure("生成服务已重启，本次任务中断，请重新发送")
            if time.monotonic() >= deadline:
                raise GenerationFailure(timeout_message)
        if stop.is_set():
            raise GenerationFailure("生成服务已重启，本次任务中断，请重新发送")
        if process.returncode:
            raise GenerationFailure(failure)
    finally:
        terminate_group(process)
        for reader in readers:
            reader.join(timeout=5)
        process.stdout.close()
        process.stderr.close()
    if overflow.is_set():
        raise GenerationFailure(failure)
    return bytes(output)
