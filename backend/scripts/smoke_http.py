"""Real HTTP smoke test with a temporary database and a restarted Uvicorn process.

Run in backend: python scripts/smoke_http.py
To exercise Vite proxy too, run frontend first and add --via-frontend.
"""

import argparse
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx
from PIL import Image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--via-frontend", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    base = "http://127.0.0.1:5173" if args.via_frontend else "http://127.0.0.1:8000"
    with tempfile.TemporaryDirectory(prefix="binagent-smoke-") as directory:
        temp = Path(directory)
        env = {
            **os.environ,
            "ENVIRONMENT": "development",
            "MAIL_MODE": "outbox",
            "DATABASE_URL": f"sqlite:///{(temp / 'smoke.db').as_posix()}",
            "OUTBOX_DIR": str(temp / "outbox"),
            "SECRET_KEY": "smoke-only-" + "x" * 40,
            "ALLOWED_ORIGINS": '["http://127.0.0.1:5173"]',
        }
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root, env=env, check=True
        )
        with (temp / "server.log").open("w+", encoding="utf-8") as log:
            process = None

            def stop():
                if process and process.poll() is None:
                    # Windows virtualenv executables may launch a child interpreter.
                    # Wait for the whole owned tree, so it cannot retain the log/port.
                    if os.name == "nt":
                        subprocess.run(
                            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            check=True,
                        )
                    else:
                        process.terminate()
                    process.wait(timeout=10)

            def start():
                nonlocal process
                with socket.socket() as probe:
                    if probe.connect_ex(("127.0.0.1", 8000)) == 0:
                        raise RuntimeError("Smoke test requires port 8000 to be free")
                process = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "app.main:create_app",
                        "--factory",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        "8000",
                        "--no-proxy-headers",
                    ],
                    cwd=root,
                    env=env,
                    stdout=log,
                    stderr=log,
                )
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError("Smoke server could not start; ensure port 8000 is free")
                    try:
                        if httpx.get(f"{base}/api/health", timeout=2).status_code == 200:
                            return
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.15)
                raise RuntimeError("Smoke server readiness timeout")

            try:
                start()
                with httpx.Client(
                    base_url=base, headers={"Origin": "http://127.0.0.1:5173"}
                ) as client:
                    assert client.get("/api/auth/me").status_code == 401
                    assert (
                        client.post(
                            "/api/auth/email-code", json={"email": "123456@qq.com"}
                        ).status_code
                        == 200
                    )
                    entry = json.loads(
                        next((temp / "outbox").glob("*.json")).read_text(encoding="utf-8")
                    )
                    response = client.post(
                        "/api/auth/login", json={"email": entry["to"], "code": entry["code"]}
                    )
                    assert response.status_code == 200
                    identity = response.json()["id"]
                    assert response.json()["has_password"] is False
                    assert client.post("/api/conversations").status_code == 403
                    assert (
                        client.post(
                            "/api/auth/password/setup", json={"password": "Smoke-password-2026"}
                        ).status_code
                        == 200
                    )
                    assert client.post("/api/auth/logout").status_code == 200
                    response = client.post(
                        "/api/auth/password-login",
                        json={"email": entry["to"], "password": "Smoke-password-2026"},
                    )
                    assert response.status_code == 200 and response.json()["id"] == identity
                    assert len(list((temp / "outbox").glob("*.json"))) == 1
                    response = client.patch("/api/users/me", json={"nickname": "HTTP联调用户"})
                    assert response.status_code == 200
                    chat = client.post("/api/conversations", json={}).json()["id"]
                    image = io.BytesIO()
                    Image.new("RGB", (12, 9), "coral").save(image, format="PNG")
                    submitted = client.post(
                        f"/api/conversations/{chat}/messages",
                        data={
                            "text": "HTTP smoke reference image",
                            "client_message_id": str(uuid.uuid4()),
                            "aspect_ratio": "9:16",
                        },
                        files={"files": ("reference.png", image.getvalue(), "image/png")},
                    )
                    assert submitted.status_code == 201
                    turn = submitted.json()["messages"]
                    job_id = turn[1]["job"]["id"]
                    reference_url = turn[0]["attachments"][0]["url"]
                    assert client.get(reference_url).status_code == 200
                    stop()
                    start()
                    restored = client.get("/api/auth/me").json()
                    assert restored["id"] == identity and restored["nickname"] == "HTTP联调用户"
                    history = client.get(f"/api/conversations/{chat}/messages").json()["messages"]
                    assert len(history) == 2 and history[0]["text"] == "HTTP smoke reference image"
                    assert history[1]["job"]["aspect_ratio"] == "9:16"
                    assert client.get(reference_url).status_code == 200
                    # Test fixture only: exercise trusted publication without pretending
                    # that an unavailable model generated a result in the real database.
                    subprocess.run(
                        [
                            sys.executable,
                            "-c",
                            "import io,sys; from PIL import Image; from app.config import Settings; from app.db import build_engine; from app.chat.pipeline import set_job_state,publish_result; b=io.BytesIO(); Image.new('RGB',(10,10),'blue').save(b,format='PNG'); e=build_engine(Settings().database_url); set_job_state(e,sys.argv[1],'processing'); publish_result(e,sys.argv[1],'Smoke test fixture',[b.getvalue()]); e.dispose()",
                            job_id,
                        ],
                        cwd=root,
                        env=env,
                        check=True,
                    )
                    completed = client.get(f"/api/conversations/{chat}/messages").json()["messages"]
                    assert len(completed) == 3 and completed[-1]["role"] == "assistant"
                    assert client.get(completed[-1]["attachments"][0]["url"]).status_code == 200
                    assert client.delete(f"/api/conversations/{chat}").status_code == 204
                    assert client.get(reference_url).status_code == 404
                    assert client.post("/api/auth/logout").status_code == 200
                    assert client.get("/api/auth/me").status_code == 401
                    if args.via_frontend:
                        assert "root" in client.get("/").text
                print(
                    "HTTP smoke passed: email registration, mandatory password setup, password login without mail, ratio upload/history, restart persistence, private image retrieval, result fixture publication, deletion, logout"
                )
            finally:
                stop()


if __name__ == "__main__":
    main()
