"""RabbitMQ wakes the FIFO worker. Only persisted state determines the SSE event."""
import json
import os
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor


def notify(channel, exchange, key, job_id, snapshot):
    if not job_id:
        return
    status = snapshot(job_id)
    if status not in {"failed", "succeeded"}:
        return
    import pika
    channel.basic_publish(
        exchange=exchange, routing_key=key, mandatory=True,
        body=json.dumps({"job_id": job_id, "status": status}).encode(),
        properties=pika.BasicProperties(content_type="application/json", delivery_mode=2),
    )


def serve(process, snapshot, stop):
    import pika
    url = os.getenv("RABBITMQ_URL", "amqp://binagent:binagent_dev_pwd@127.0.0.1:5672/")
    exchange = os.getenv("RABBITMQ_EXCHANGE", "binagent.generation")
    queue = os.getenv("RABBITMQ_JOB_QUEUE", "binagent.generation.jobs")
    key = os.getenv("RABBITMQ_EVENT_ROUTING_KEY", "job.event")
    conn = pika.BlockingConnection(pika.URLParameters(url))
    try:
        ch = conn.channel()
        ch.queue_declare(queue=queue, passive=True)
        ch.confirm_delivery()
        ch.basic_qos(prefetch_count=1)
        # Idle timeout also drains jobs missed during downtime or a pause.
        with ThreadPoolExecutor(max_workers=1) as pool:
            for method, _, body in ch.consume(queue, inactivity_timeout=3):
                if stop.is_set():
                    break
                requested = None
                if method:
                    try:
                        requested = json.loads(body).get("job_id")
                    except (ValueError, AttributeError):
                        pass
                    if not isinstance(requested, str) or not requested:
                        ch.basic_reject(method.delivery_tag, requeue=False)
                        continue
                future = pool.submit(process)
                while not future.done():
                    conn.process_data_events(time_limit=0.5)
                actual = future.result()
                notify(ch, exchange, key, actual, snapshot)
                if method:
                    if requested != actual:
                        notify(ch, exchange, key, requested, snapshot)
                    ch.basic_ack(method.delivery_tag)
    finally:
        if conn.is_open:
            conn.close()


if __name__ == "__main__":
    default = Path(__file__).resolve().parents[2] / "binagent/binagent-main/binagent-main/backend"
    bundled = Path(__file__).resolve().parents[2] / "backend"
    if (bundled / "app/config.py").is_file():
        default = bundled
    root = Path(os.getenv("BINAGENT_PY_BACKEND", str(default))).resolve()
    if not (root / "app/config.py").is_file():
        raise SystemExit("Set BINAGENT_PY_BACKEND to the existing Python backend directory")
    sys.path.insert(0, str(root))
    from generation_runtime import main
    main()
