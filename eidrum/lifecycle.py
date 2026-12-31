"""Single owner for EIDRUM server, backup and optional mobile bridge lifecycle."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import zipfile
import uuid


def start_auto_backup(server):
    from .server import write_auto_backup

    stop = threading.Event()

    def loop():
        while not stop.is_set():
            try:
                path = write_auto_backup(server, keep=7)
                if path:
                    print("EIDRUM backup:", path, flush=True)
            except Exception as exc:
                print("EIDRUM automatic backup failed:", type(exc).__name__, flush=True)
            if stop.wait(24 * 60 * 60):
                break

    thread = threading.Thread(target=loop, name="eidrum-auto-backup", daemon=True)
    thread.start()
    return stop, thread


def write_maintenance_backup(server):
    """Create and verify a fresh, atomic snapshot after all writers have stopped."""
    from .server import create_backup_bytes

    data_dir = Path(server.store.path).parent
    backup_dir = data_dir / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = backup_dir / f"maintenance-{stamp}-{os.getpid()}.zip"
    temporary = target.with_suffix(".zip.tmp")
    payload = create_backup_bytes(server.store)
    with temporary.open("xb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        with zipfile.ZipFile(temporary, "r") as archive:
            if archive.testzip() is not None or "database.sqlite3" not in archive.namelist():
                raise RuntimeError("Maintenance backup archive verification failed")
            with tempfile.TemporaryDirectory(prefix="eidrum-backup-check-") as folder:
                database = Path(folder) / "database.sqlite3"
                database.write_bytes(archive.read("database.sqlite3"))
                connection = sqlite3.connect(str(database))
                try:
                    if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise RuntimeError("Maintenance backup database integrity check failed")
                    required = {"chats", "messages", "memories", "attachments"}
                    actual = {row[0] for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )}
                    if not required.issubset(actual):
                        raise RuntimeError("Maintenance backup database schema is incomplete")
                    archive_names = set(archive.namelist())
                    for row in connection.execute("SELECT path FROM attachments"):
                        filename = Path(row[0]).name
                        if not filename or "attachments/" + filename not in archive_names:
                            raise RuntimeError("Maintenance backup is missing an attachment")
                finally:
                    connection.close()
        os.replace(temporary, target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    return {"path": str(target), "sha256": digest, "bytes": target.stat().st_size}


class LifecycleOwner:
    """Owns the live threads and performs maintenance outside HTTP handlers."""

    def __init__(self, server, *, bridge_target=None, bridge_config=None, on_stopped=None):
        self.server = server
        self.bridge_target = bridge_target
        self.bridge_config = bridge_config
        self.on_stopped = on_stopped
        self.serve_thread = None
        self.backup_stop = None
        self.backup_thread = None
        self.bridge_stop = None
        self.bridge_thread = None
        self.maintenance_thread = None
        self.stopped = threading.Event()
        self.blocked = threading.Event()
        self._lock = threading.Lock()
        self._started = False
        self.server.lifecycle_owner = self

    def start(self):
        with self._lock:
            if self._started:
                raise RuntimeError("EIDRUM lifecycle already started")
            self._started = True
        self._write_state({"state": "running", "pid": os.getpid()})
        try:
            self.serve_thread = threading.Thread(
                target=self.server.serve_forever, daemon=True, name="eidrum-http"
            )
            self.serve_thread.start()
            self.backup_stop, self.backup_thread = start_auto_backup(self.server)
            if self.bridge_target is not None:
                self.bridge_stop = threading.Event()
                self.bridge_thread = threading.Thread(
                    target=self.bridge_target,
                    args=(self.server, self.bridge_config, self.bridge_stop),
                    daemon=True,
                    name="eidrum-mobile-bridge",
                )
                self.bridge_thread.start()
        except Exception:
            self.close_normal()
            raise
        return self

    def request_maintenance(self):
        with self._lock:
            if not self._started or self.maintenance_thread is not None:
                return False
            if not self.server.reserve_maintenance():
                return False
            try:
                self._write_state({"state": "draining", "pid": os.getpid()})
            except Exception:
                self.server.cancel_maintenance_reservation()
                return False
            self.maintenance_thread = threading.Thread(
                target=self._maintenance, daemon=True, name="eidrum-maintenance"
            )
            try:
                self.maintenance_thread.start()
            except Exception:
                self.maintenance_thread = None
                self.server.cancel_maintenance_reservation()
                self._write_state({"state": "running", "pid": os.getpid()})
                return False
            return True

    def _write_state(self, value):
        path = Path(self.server.store.path).parent / "maintenance-state.json"
        temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
        encoded = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
        try:
            with temporary.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            for attempt in range(20):
                try:
                    os.replace(temporary, path)
                    break
                except PermissionError:
                    if attempt == 19:
                        raise
                    time.sleep(0.05)
        finally:
            temporary.unlink(missing_ok=True)

    def _maintenance(self):
        if not self.server.wait_for_requests(timeout=30):
            self.server.cancel_maintenance_reservation()
            self._write_state({"state": "busy", "reason": "request_drain_timeout",
                               "pid": os.getpid()})
            with self._lock:
                self.maintenance_thread = None
            return
        result = self.server.shutdown_for_maintenance(
            self.serve_thread, self.backup_stop, self.backup_thread,
            bridge_stop=self.bridge_stop, bridge_thread=self.bridge_thread,
        )
        if result.get("state") == "busy":
            self.server.cancel_maintenance_reservation()
            self._write_state({**result, "pid": os.getpid()})
            with self._lock:
                self.maintenance_thread = None
            return
        if result.get("state") != "quiescent":
            self._write_state({**result, "pid": os.getpid()})
            self.blocked.set()
            return
        try:
            backup = write_maintenance_backup(self.server)
        except Exception as exc:
            self._write_state({"state": "backup_failed", "reason": type(exc).__name__,
                               "pid": os.getpid()})
        else:
            self._write_state({"state": "quiescent", "pid": os.getpid(), "backup": backup})
        self.stopped.set()
        if self.on_stopped is not None:
            try:
                self.on_stopped()
            except Exception:
                pass

    def close_normal_blocking(self):
        """Keep the process alive until ordinary shutdown is genuinely quiescent."""
        while True:
            result = self.close_normal()
            if result.get("state") == "quiescent":
                return result
            time.sleep(0.5)

    def close_normal(self):
        """Graceful ordinary shutdown; never closes resources under a live worker."""
        if self.bridge_stop is not None:
            self.bridge_stop.set()
            if self.bridge_thread is not None:
                self.bridge_thread.join(timeout=10)
                if self.bridge_thread.is_alive():
                    return {"state": "not_quiescent", "worker": "mobile_bridge"}
        if self.backup_stop is not None:
            self.backup_stop.set()
        if self.backup_thread is not None:
            self.backup_thread.join(timeout=15)
            if self.backup_thread.is_alive():
                return {"state": "not_quiescent", "worker": "backup"}
        if self.serve_thread is not None and self.serve_thread.is_alive():
            self.server.shutdown()
            self.serve_thread.join(timeout=10)
            if self.serve_thread.is_alive():
                return {"state": "not_quiescent", "worker": "http"}
        self.server.server_close()
        return {"state": "quiescent"}