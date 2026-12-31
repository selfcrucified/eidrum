"""Local bridge-stop fixture; no network, keys, or running EIDRUM."""
import json
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from mobile.host import run_bridge


class BridgeMaintenanceTests(unittest.TestCase):
    def test_stop_before_connect_does_not_create_connection(self):
        stop = threading.Event()
        stop.set()
        def unexpected(*args, **kwargs):
            self.fail("connection created after stop")
        fake = SimpleNamespace(WebSocketApp=unexpected, WebSocketException=OSError)
        with patch.dict(sys.modules, {"websocket": fake}):
            run_bridge(SimpleNamespace(server_port=1, token="fixture"),
                       {"url": "fixture", "agent_key": "fixture"}, stop)

    def test_stop_closes_transport_and_waits_for_forwarding_worker(self):
        stop = threading.Event()
        connected = threading.Event()
        closing = threading.Event()
        forwarding = threading.Event()
        release = threading.Event()
        cancelled = threading.Event()
        finished = threading.Event()
        instances = []

        class FakeApp:
            def __init__(self, _url, **callbacks):
                instances.append(self)
                self.callbacks = callbacks
            def close(self):
                closing.set()
            def run_forever(self, **_):
                self.callbacks["on_open"](self)
                self.callbacks["on_message"](self, json.dumps({
                    "id": "00000000-0000-0000-0000-000000000001",
                    "method": "GET", "path": "/api/bootstrap"}))
                connected.set()
                if not closing.wait(3):
                    raise OSError("fixture connection timed out")
                self.callbacks["on_close"](self)

        class FakeForwarder:
            def __init__(self, *_):
                pass
            def forward(self, _message, _emit, cancel):
                forwarding.set()
                if cancel.wait(3):
                    cancelled.set()
                release.wait(3)

        fake = SimpleNamespace(WebSocketApp=FakeApp, WebSocketException=OSError)
        def run():
            run_bridge(SimpleNamespace(server_port=1, token="fixture"),
                       {"url": "fixture", "agent_key": "fixture"}, stop)
            finished.set()

        with patch.dict(sys.modules, {"websocket": fake}), patch("mobile.host.Forwarder", FakeForwarder):
            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            try:
                self.assertTrue(connected.wait(2))
                self.assertTrue(forwarding.wait(2))
                stop.set()
                self.assertTrue(closing.wait(2))
                self.assertTrue(cancelled.wait(2))
                self.assertFalse(finished.is_set(), "maintenance reported ready with a live worker")
                release.set()
                self.assertTrue(finished.wait(2))
                self.assertEqual(len(instances), 1)
            finally:
                stop.set()
                release.set()
                thread.join(3)

if __name__ == "__main__":
    unittest.main()
