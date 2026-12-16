import json
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace
import mq_worker


class BridgeTest(unittest.TestCase):
    def simulate(self, actual, states, requested="B", error=False):
        pika = Mock()
        conn = pika.BlockingConnection.return_value
        ch = conn.channel.return_value
        ch.consume.return_value = [(SimpleNamespace(delivery_tag=11), None,
                                    json.dumps({"job_id": requested}).encode())]
        if error:
            ch.basic_publish.side_effect = RuntimeError("no route")
        with patch.dict("sys.modules", {"pika": pika}):
            if error:
                with self.assertRaises(RuntimeError):
                    mq_worker.serve(lambda: actual, states.get, SimpleNamespace(is_set=lambda: False))
                ch.basic_ack.assert_not_called()
                return
            mq_worker.serve(lambda: actual, states.get, SimpleNamespace(is_set=lambda: False))
        ch.basic_ack.assert_called_once_with(11)
        return [json.loads(c.kwargs["body"]) for c in ch.basic_publish.call_args_list]

    def test_fifo_differs_from_message(self):
        self.assertEqual(self.simulate("A", {"A":"succeeded","B":"queued"}),
                         [{"job_id":"A","status":"succeeded"}])

    def test_handled_failure(self):
        self.assertEqual(self.simulate("B", {"B":"failed"}), [{"job_id":"B","status":"failed"}])

    def test_no_claim(self):
        self.assertEqual(self.simulate(None, {"B":"queued"}), [])

    def test_replay(self):
        self.assertEqual(self.simulate(None, {"B":"failed"}), [{"job_id":"B","status":"failed"}])

    def test_publish_exception(self):
        self.simulate("B", {"B":"succeeded"}, error=True)
