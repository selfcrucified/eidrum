"""Local bridge-stop fixture; no network, keys, or running EIDRUM."""
import json
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from mobile.host import run_bridge
from eidrum.server import Server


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

class LifecycleDrainTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.server = Mock()
        self.server.agent_runner.thread = None
        self.server.curator.worker = None
        self.server.knowledge.thread = None
        self.server.summaries.thread = None
        self.server.semantic.worker = None
        self.server.begin_maintenance.side_effect = lambda: self.events.append("gate") or True
        self.server.shutdown.side_effect = lambda: self.events.append("shutdown")
        self.server.server_close.side_effect = lambda: self.events.append("close")
        self.http = self.thread("http")
        self.backup = self.thread("backup")
        self.bridge = self.thread("bridge")
        self.backup_stop = Mock()
        self.backup_stop.set.side_effect = lambda: self.events.append("backup_stop")
        self.bridge_stop = Mock()
        self.bridge_stop.set.side_effect = lambda: self.events.append("bridge_stop")

    def thread(self, name):
        thread = Mock()
        thread.is_alive.return_value = True
        def join(timeout):
            self.events.append(name + "_join")
            thread.is_alive.return_value = False
        thread.join.side_effect = join
        return thread

    def stop(self, **kwargs):
        return Server.shutdown_for_maintenance(
            self.server, self.http, self.backup_stop, self.backup, **kwargs)

    def test_transport_drains_before_http_shutdown(self):
        self.assertEqual(self.stop(bridge_stop=self.bridge_stop,
                                   bridge_thread=self.bridge)["state"], "quiescent")
        self.assertEqual(self.events, ["gate", "bridge_stop", "bridge_join",
                                        "backup_stop", "shutdown", "http_join",
                                        "close", "backup_join"])

    def test_busy_does_not_signal_any_workers(self):
        self.server.begin_maintenance.side_effect = None
        self.server.begin_maintenance.return_value = False
        self.assertEqual(self.stop(bridge_stop=self.bridge_stop,
                                   bridge_thread=self.bridge)["state"], "busy")
        self.assertEqual(self.events, [])

    def test_incomplete_or_unstarted_bridge_is_not_ready(self):
        self.assertEqual(self.stop(bridge_stop=self.bridge_stop)["state"], "not_ready")
        self.bridge.is_alive.return_value = False
        self.assertEqual(self.stop(bridge_stop=self.bridge_stop,
                                   bridge_thread=self.bridge)["state"], "not_ready")
        self.assertEqual(self.events, [])
        self.server.begin_maintenance.assert_not_called()

    def test_stalled_bridge_blocks_install_and_http_shutdown(self):
        self.bridge.join.side_effect = lambda timeout: self.events.append("bridge_timeout")
        self.assertEqual(self.stop(bridge_stop=self.bridge_stop,
                                   bridge_thread=self.bridge)["state"], "not_quiescent")
        self.assertEqual(self.events, ["gate", "bridge_stop", "bridge_timeout"])
        self.bridge.join.assert_called_once_with(timeout=10)
        self.server.shutdown.assert_not_called()
        self.backup_stop.set.assert_not_called()

    def test_bridge_failure_blocks_install(self):
        self.bridge.join.side_effect = RuntimeError("fixture")
        self.assertEqual(self.stop(bridge_stop=self.bridge_stop,
                                   bridge_thread=self.bridge)["state"], "not_quiescent")
        self.server.shutdown.assert_not_called()


class LifecycleOwnerIntegrationTests(unittest.TestCase):
    def test_pending_gate_blocks_new_requests_until_existing_request_drains(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock

        with tempfile.TemporaryDirectory() as folder:
            server = Server(Path(folder) / "chat.sqlite3", provider=Mock(), background_workers=False)
            try:
                self.assertTrue(server.enter_request())
                self.assertTrue(server.reserve_maintenance())
                self.assertFalse(server.enter_request())
                self.assertFalse(server.wait_for_requests(timeout=0.01))
                server.leave_request()
                self.assertTrue(server.wait_for_requests(timeout=0.1))
                self.assertTrue(server.begin_maintenance())
                self.assertFalse(server.enter_request())
            finally:
                server.server_close()

    def test_control_endpoint_drains_and_verifies_fresh_backup(self):
        import json
        import tempfile
        import urllib.request
        from pathlib import Path
        from unittest.mock import Mock
        from eidrum.lifecycle import LifecycleOwner

        with tempfile.TemporaryDirectory() as folder:
            server = Server(Path(folder) / "chat.sqlite3", provider=Mock(), background_workers=False)
            owner = LifecycleOwner(server).start()
            request = urllib.request.Request(
                server.url + "/api/admin/maintenance",
                data=b'{"action":"prepare"}',
                headers={
                    "Content-Type": "application/json",
                    "X-Eidrum-Control-Token": server.control_token,
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=5) as response:
                    self.assertEqual(response.status, 202)
                    self.assertEqual(json.loads(response.read()), {
                        "accepted": True, "state": "draining"
                    })
                self.assertTrue(owner.stopped.wait(8), "maintenance did not finish")
                state = json.loads((Path(folder) / "maintenance-state.json").read_text())
                self.assertEqual(state["state"], "quiescent")
                backup = Path(state["backup"]["path"])
                self.assertTrue(backup.is_file())
                self.assertEqual(len(state["backup"]["sha256"]), 64)
            finally:
                if not owner.stopped.is_set():
                    owner.close_normal()

    def test_busy_maintenance_can_be_retried_after_agent_finishes(self):
        import json
        import tempfile
        import time
        from pathlib import Path
        from threading import Event, Thread
        from unittest.mock import Mock
        from eidrum.lifecycle import LifecycleOwner

        with tempfile.TemporaryDirectory() as folder:
            server = Server(Path(folder) / "chat.sqlite3", provider=Mock(), background_workers=False)
            release = Event()
            agent = Thread(target=release.wait, daemon=True)
            server.agent_runner.thread = agent
            agent.start()
            owner = LifecycleOwner(server).start()
            state_path = Path(folder) / "maintenance-state.json"
            try:
                self.assertEqual(json.loads(state_path.read_text())["state"], "running")
                self.assertTrue(owner.request_maintenance())
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if state_path.exists() and json.loads(state_path.read_text()).get("state") == "busy":
                        break
                    time.sleep(0.02)
                self.assertEqual(json.loads(state_path.read_text())["state"], "busy")
                self.assertTrue(server.enter_request())
                server.leave_request()
                release.set()
                agent.join(2)
                self.assertTrue(owner.request_maintenance())
                self.assertTrue(owner.stopped.wait(8))
                self.assertEqual(json.loads(state_path.read_text())["state"], "quiescent")
            finally:
                release.set()
                agent.join(2)
                if not owner.stopped.is_set():
                    owner.close_normal_blocking()

    def test_control_endpoint_rejects_invalid_token(self):
        import tempfile
        import urllib.error
        import urllib.request
        from pathlib import Path
        from unittest.mock import Mock
        from eidrum.lifecycle import LifecycleOwner

        with tempfile.TemporaryDirectory() as folder:
            server = Server(Path(folder) / "chat.sqlite3", provider=Mock(), background_workers=False)
            owner = LifecycleOwner(server).start()
            request = urllib.request.Request(
                server.url + "/api/admin/maintenance",
                data=b'{"action":"prepare"}',
                headers={
                    "Content-Type": "application/json",
                    "X-Eidrum-Control-Token": "0" * 64,
                },
                method="POST",
            )
            try:
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(request, timeout=5)
                self.assertEqual(error.exception.code, 403)
                self.assertFalse(server._maintenance_pending)
                self.assertFalse(owner.stopped.is_set())
            finally:
                owner.close_normal()

    def test_mobile_bridge_does_not_expose_control_route(self):
        from mobile.host import permitted
        self.assertFalse(permitted("POST", "/api/admin/maintenance"))


if __name__ == "__main__":
    unittest.main()