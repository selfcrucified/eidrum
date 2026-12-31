"""Loopback web server, chat API and explicit bounded agent tool execution."""
import base64
import io
import json
import shutil
import sqlite3
import subprocess
import tempfile
import time
import zipfile
import mimetypes
import os
import platform
import re
import secrets
import threading
import uuid
import zipfile
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote
from .agent_tools import AGENT_TOOL_DEFINITIONS, execute_agent_tool, infer_project_search
from .provider import OllamaProvider
from .storage import Store, DEFAULT_PERSONA, AGENT_EVENT_SCHEMA
from .dialogue import (DialogueIntent, resolve_intent, dialogue_system, disputed_context, strip_model_echo,
                       quoted_dialogue, LeadingEchoFilter, clarification_text, decline_text,
                       choice_context, focused_history, LOCAL_CONTINUE)
from .execution import FOCUSED as EXECUTION_FOCUS, EXECUTION_STYLE, confirmation_prompt, execution_contract, formatted_stream
from .source_lookup import parse_source_request, exact_field, extract_text
from .generation_guard import guarded_factual_stream
from dataclasses import replace
from .agent_runner import AgentTaskRunner
from .chatgpt_import import preview_chatgpt_export, import_chatgpt_export
from .curator import curate as curate_memory, MemoryCurator, migrate_curator_schema
from .brand import voice_model_path
from .semantic import SemanticMemory, migrate_semantic_schema, hybrid_records
from .projects import UNSET, migrate_project_schema, project_context, workspace_for_project
from .documents import (migrate_document_schema, extract_document, recall_documents, document_lines,
                        current_file_context, DOCUMENT_CHARS, DOCUMENT_LIMIT, requested_document, latest_document_intent)
from .summaries import (migrate_summary_schema, SummaryWorker, summary_status, configure_summaries,
                        list_summaries, recall_summaries, summary_lines, SUMMARY_CHARS)
from .links import migrate_link_schema, related_records, related_lines, LINK_CHARS
from .episodes import EPISODE_CHARS, episode_intent, episode_terms, recall_episodes, episode_lines, migrate_episode_schema
from .continuation import (TASK_CHARS, task_checkpoints, task_reference, resume_snapshot, RESUME_CHARS, RESUME_HEADING, exact_checkpoint_code)
from .review import migrate_review_schema, reviewed_stream
from .routing import AUTO_TOOL_NAMES, choose_route, context_limits, migrate_routing_schema
from .contextual_reasoning import derive_contextual, parse_edit, MAX_CHAIN
from .reasoning import LOGICAL_RULES
from .model_routing import Choice, choose_model, get_settings as model_routing_settings, save_settings as save_model_routing
from .model_calibration import MAX_REPORT_CHARS, installed_digests, recommend as recommend_calibrated_models
from .thinking import DEPTH_MODES, ThinkingChoice, choose_thinking, thinking_stream
from .thinking_calibration import SWEEP_VERSION, recommend_depth
from .formalization import PlanError, model_plan, render_answer as render_plan_answer, ONLY_NUMBER
from .grounding import (EvidenceLedger, CitationFilter, INSTRUCTION as GROUNDING_INSTRUCTION,
                        wants_grounding, migrate_grounding_schema)
from .conflicts import migrate_conflict_schema, revision_watch, correction_candidate, conflict_lines, CONFLICT_CHARS
from .knowledge import KnowledgeGraph, migrate_knowledge_schema
from .background import IdlePolicy
from .timeline import migrate_timeline_schema, split_remember, temporal_query, timeline_lines, HISTORY_CHARS, date_label
from .recall import (RECENT_CHARS, RECENT_MESSAGES, FACT_CHARS, RECALL_CHARS, RECALL_LIMIT,
                     keywords, excerpt, select_facts, recall_lines, resume_intent)

WEB = Path(__file__).parent / "web"
ASSETS = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"), "/style.css": ("style.css", "text/css; charset=utf-8"), "/shunt.js": ("shunt.js", "text/javascript; charset=utf-8"), "/shunt-sit.webp": ("shunt-sit.webp", "image/webp")}
CHAT_ROUTE = re.compile(r"^/api/chats/([a-f0-9]{32})(/send)?$")
MAX_BODY = 180 * 1024 * 1024
MAX_ATTACHMENT = 8 * 1024 * 1024
ATTACH_ROUTE = re.compile(r"^/api/chats/([a-f0-9]{32})/attachments$")
ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".txt", ".md", ".csv", ".json", ".log", ".py", ".js", ".css", ".html", ".xml", ".yaml", ".yml", ".pdf", ".docx"}



def release_comfyui_memory():
    try:
        request = urllib.request.Request(
            "http://127.0.0.1:8188/free",
            data=json.dumps({"unload_models": True, "free_memory": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5):
            pass
    except Exception:
        pass



SENSITIVE_MEMORY = re.compile(
        r"\b(диабет|инсулин|болезн|диагноз|лекарств|здоров|религи|политическ|партия|"
        r"сексуальн|ориентац|парол|токен|api.?key|паспорт|банковск|номер карты)\b",
    re.IGNORECASE,
)


def keyed_memory_candidate(prompt):
    """Narrow single-valued declarations only; all ordinary suggestions require approval."""
    if SENSITIVE_MEMORY.search(prompt):
        return None
    patterns = (
        (r"^меня (?:теперь )?зовут\s+(.+)$", "имя", "Пользователь", "Имя пользователя"),
        (r"^я (?:теперь )?живу ((?:в|на)\s+.+)$", "место проживания", "Пользователь", "Место проживания"),
        (r"^мо[йё] основн(?:ой|ое) компьютер\s*(?:[:—-]|это)\s*(.+)$", "основной компьютер", "Техника", "Основной компьютер"),
    )
    for pattern, key, category, label in patterns:
        match = re.fullmatch(pattern, prompt.strip(), re.IGNORECASE)
        if match:
            value = match[1].strip(" .")
            if 1 <= len(value) <= 180 and not re.search(r"[!?;\n]", value):
                return label + ": " + value, category, key
    return None


def memory_candidates(prompt):
    """Conservative candidates; never writes directly to saved memory."""
    if SENSITIVE_MEMORY.search(prompt):
        return []
    patterns = [
        (r"\bя предпочитаю\s+(.+)", "Предпочтения", "Пользователь предпочитает"),
        (r"\bмне нравится\s+(.+)", "Предпочтения", "Пользователю нравится"),
        (r"\bя люблю\s+(.+)", "Предпочтения", "Пользователь любит"),
        (r"\bя не люблю\s+(.+)", "Предпочтения", "Пользователь не любит"),
        (r"\bмне не нравится\s+(.+)", "Предпочтения", "Пользователю не нравится"),
        (r"\bмне важно\s+(.+)", "Ценности", "Для пользователя важно"),
        (r"\bя работаю\s+(.+)", "Работа", "Пользователь работает"),
        (r"\bмой проект\s+(.+)", "Проекты", "Проект пользователя"),
    ]
    found = []
    for pattern, category, prefix in patterns:
        match = re.search(pattern, prompt, re.IGNORECASE)
        if not match:
            continue
        detail = re.split(r"[\n.!?;]", match.group(1), maxsplit=1)[0].strip(" ,:—-")
        if 5 <= len(detail) <= 180:
            found.append((prefix + " " + detail, category))
        if len(found) >= 2:
            break
    return found



def create_backup_bytes(store):
    data_dir = store.path.parent
    buffer = io.BytesIO()
    source = sqlite3.connect(str(store.path))
    snapshot = sqlite3.connect(":memory:")
    try:
        source.backup(snapshot)
        # Derived embeddings can grow much larger than source text. Preserve
        # model selection and all originals; rebuild vectors after restore.
        if snapshot.execute("SELECT 1 FROM semantic_sources UNION ALL SELECT 1 FROM document_vectors LIMIT 1").fetchone():
            snapshot.execute("DELETE FROM semantic_chunks")
            snapshot.execute("DELETE FROM semantic_sources")
            snapshot.execute("DELETE FROM document_vectors")
            snapshot.execute("UPDATE semantic_settings SET model_key='' WHERE id=1")
            snapshot.commit()
            snapshot.execute("VACUUM")
        database = snapshot.serialize()
    finally:
        snapshot.close()
        source.close()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr("database.sqlite3", database)
        for folder_name in ("attachments", "generated", "agent_workspace"):
            folder = data_dir / folder_name
            if folder.exists():
                for path in folder.rglob("*"):
                    if path.is_file():
                        archive.write(path, (Path(folder_name) / path.relative_to(folder)).as_posix())
    return buffer.getvalue()


def restore_backup_bytes(store, payload):
    if not payload or len(payload) > 128 * 1024 * 1024:
        raise ValueError("Архив пустой или превышает 128 МБ")
    data_dir = store.path.parent
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        infos = archive.infolist()
        if len(infos) > 1000:
            raise ValueError("В архиве слишком много файлов")
        total = sum(item.file_size for item in infos)
        if total > 512 * 1024 * 1024:
            raise ValueError("Распакованный архив превышает 512 МБ")
        allowed = {"database.sqlite3", "attachments", "generated", "agent_workspace"}
        for item in infos:
            name = item.filename.replace("\\", "/")
            parts = Path(name).parts
            if name.startswith("/") or ".." in parts or not parts or parts[0] not in allowed:
                raise ValueError("В архиве обнаружен недопустимый путь")
            mode = (item.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise ValueError("Символические ссылки в резервной копии запрещены")
            if item.compress_size and item.file_size / item.compress_size > 200:
                raise ValueError("Подозрительная степень сжатия в архиве")
        if "database.sqlite3" not in archive.namelist():
            raise ValueError("В архиве нет базы данных EIDRUM")
        with tempfile.TemporaryDirectory(prefix="eidrum-restore-", dir=data_dir.parent) as temp:
            stage = Path(temp)
            database_path = stage / "database.sqlite3"
            database_path.write_bytes(archive.read("database.sqlite3"))
            for item in infos:
                if item.is_dir() or item.filename == "database.sqlite3":
                    continue
                target = stage.joinpath(*Path(item.filename.replace("\\", "/")).parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(item))
            db = sqlite3.connect(str(database_path))
            db.row_factory = sqlite3.Row
            try:
                integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
                tables = {row[0] for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )}
                if integrity != "ok" or not {"chats", "messages", "memories", "attachments"}.issubset(tables):
                    raise ValueError("База данных в архиве повреждена или несовместима")
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS memory_suggestions (
                      id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT NOT NULL,
                      category TEXT NOT NULL DEFAULT 'Общее', source_chat TEXT, created REAL NOT NULL);
                    CREATE TABLE IF NOT EXISTS persona_profiles (
                      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
                      persona TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL);
                    CREATE TABLE IF NOT EXISTS tool_events (
                      id INTEGER PRIMARY KEY AUTOINCREMENT,
                      chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
                      message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
                      name TEXT NOT NULL, arguments TEXT NOT NULL, result TEXT NOT NULL, created REAL NOT NULL);
                    CREATE TABLE IF NOT EXISTS agent_profiles (
                      role TEXT PRIMARY KEY, name TEXT NOT NULL, purpose TEXT NOT NULL,
                      instructions TEXT NOT NULL, model TEXT NOT NULL DEFAULT '');
                    CREATE TABLE IF NOT EXISTS agent_tasks (
                      id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
                      objective TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'planned',
                      steps TEXT NOT NULL DEFAULT '[]', notes TEXT NOT NULL DEFAULT '',
                      created REAL NOT NULL, updated REAL NOT NULL);
                    CREATE INDEX IF NOT EXISTS agent_tasks_updated ON agent_tasks(status,updated DESC);
                """)
                db.executescript(AGENT_EVENT_SCHEMA)
                Store.recover_interrupted_agent_tasks_db(db)
                message_columns = {row[1] for row in db.execute("PRAGMA table_info(messages)")}
                if "attachments" not in message_columns:
                    db.execute("ALTER TABLE messages ADD COLUMN attachments TEXT NOT NULL DEFAULT '[]'")
                had_memory_modes = "memory_mode" in {row["name"] for row in db.execute("PRAGMA table_info(chats)")}
                Store.migrate_persona_schema(db)
                Store.migrate_memory_schema(db)
                Store.migrate_recall_schema(db, had_memory_modes)
                migrate_timeline_schema(db)
                migrate_project_schema(db)
                migrate_document_schema(db)
                migrate_summary_schema(db)
                migrate_link_schema(db)
                migrate_episode_schema(db)
                migrate_review_schema(db)
                migrate_routing_schema(db)
                migrate_grounding_schema(db)
                migrate_conflict_schema(db)
                migrate_semantic_schema(db)
                migrate_knowledge_schema(db)
                migrate_curator_schema(db)
                rows = db.execute("SELECT id,path FROM attachments").fetchall()
                attachment_stage = stage / "attachments"
                for attachment_id, old_path in rows:
                    filename = Path(old_path).name
                    new_path = attachment_stage / filename
                    if not new_path.is_file():
                        raise ValueError("В архиве отсутствует вложение: " + filename)
                    db.execute("UPDATE attachments SET path=? WHERE id=?", (str(data_dir / "attachments" / filename), attachment_id))
                db.commit()
            finally:
                db.close()
            backups = data_dir / "backups"
            backups.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            (backups / ("pre-restore-" + stamp + ".zip")).write_bytes(create_backup_bytes(store))
            rollback = stage / "rollback"
            rollback.mkdir()
            moved_folders = []
            old_database = rollback / store.path.name
            try:
                for folder_name in ("attachments", "generated", "agent_workspace"):
                    target = data_dir / folder_name
                    old_target = rollback / folder_name
                    if target.exists():
                        os.replace(target, old_target)
                    moved_folders.append((target, old_target))
                    staged_folder = stage / folder_name
                    if staged_folder.exists():
                        os.replace(staged_folder, target)
                    else:
                        target.mkdir(parents=True, exist_ok=True)
                for suffix in ("-wal", "-shm"):
                    sidecar = Path(str(store.path) + suffix)
                    if sidecar.exists():
                        os.replace(sidecar, rollback / sidecar.name)
                if store.path.exists():
                    os.replace(store.path, old_database)
                os.replace(database_path, store.path)
            except Exception:
                if store.path.exists():
                    store.path.unlink(missing_ok=True)
                if old_database.exists():
                    os.replace(old_database, store.path)
                for suffix in ("-wal", "-shm"):
                    old_sidecar = rollback / (store.path.name + suffix)
                    if old_sidecar.exists():
                        os.replace(old_sidecar, Path(str(store.path) + suffix))
                for target, old_target in reversed(moved_folders):
                    if target.exists():
                        shutil.rmtree(target, ignore_errors=True)
                    if old_target.exists():
                        os.replace(old_target, target)
                raise
    return {"ok": True, "chats": len(store.list_chats()),
            "memories": len(store.list_memories()), "personas": len(store.list_personas())}




def write_auto_backup(server, keep=7):
    backup_dir = server.store.path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    with server.guard:
        if server.active:
            return None
        try:
            with server.agent_runner.external_edit():
                payload = create_backup_bytes(server.store)
        except RuntimeError:
            return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = backup_dir / ("auto-" + stamp + ".zip")
    temporary = target.with_suffix(".zip.tmp")
    temporary.write_bytes(payload)
    os.replace(temporary, target)
    previous = sorted(backup_dir.glob("auto-*.zip"), key=lambda path: path.stat().st_mtime, reverse=True)
    for old in previous[keep:]:
        old.unlink(missing_ok=True)
    return target


class RequestError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, path, provider=None, port=0, *, background_workers=None):
        self.store = Store(path)
        with self.store.connect() as db:
            migrate_knowledge_schema(db)
            migrate_curator_schema(db)
        self.store.recover_interrupted_agent_tasks()
        self.provider = provider or OllamaProvider()
        self.token = secrets.token_urlsafe(32)
        control_path = Path(path).parent / "maintenance-control.key"
        if control_path.is_symlink():
            raise RuntimeError("Unsafe EIDRUM maintenance control key")
        if control_path.exists():
            control_token = control_path.read_text(encoding="ascii").strip()
            if not re.fullmatch(r"[a-f0-9]{64}", control_token):
                raise RuntimeError("Invalid EIDRUM maintenance control key")
        else:
            control_token = secrets.token_hex(32)
            try:
                descriptor = os.open(str(control_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                control_token = control_path.read_text(encoding="ascii").strip()
                if not re.fullmatch(r"[a-f0-9]{64}", control_token):
                    raise RuntimeError("Invalid EIDRUM maintenance control key")
            else:
                with os.fdopen(descriptor, "w", encoding="ascii") as stream:
                    stream.write(control_token + "\n")
                    stream.flush()
                    os.fsync(stream.fileno())
        self.control_token = control_token
        self.lifecycle_owner = None
        self.active = set()
        self._maintenance_guard = threading.Condition()
        self._request_count = 0
        self._maintenance = False
        self._maintenance_pending = False
        self.guard = threading.Lock()
        self.gpu_lock = threading.Lock()
        self.summary_lock = threading.Lock()
        self.agent_runner = AgentTaskRunner(
            self.store, self.provider, Path(__file__).resolve().parent.parent,
            self.store.path.parent / "agent_workspace", self.gpu_lock
        )
        super().__init__(("127.0.0.1", port), Handler)
        if background_workers is None:
            background_workers = isinstance(self.provider, OllamaProvider)
        self.background_policy = IdlePolicy(self.active, lambda: bool(
            self.agent_runner.thread and self.agent_runner.thread.is_alive()))
        self.semantic = SemanticMemory(self.store, self.provider, self.gpu_lock,
                                       autostart=background_workers, policy=self.background_policy)
        self.summaries = SummaryWorker(self.store,self.summary_lock,self.active)
        self.knowledge = KnowledgeGraph(self.store,self.provider,self.gpu_lock,self.active,
                                        autostart=background_workers, policy=self.background_policy)
        self.curator = MemoryCurator(self.store,self.provider,self.gpu_lock,self.active,
                                     autostart=background_workers, policy=self.background_policy)

    def enter_request(self):
        """Atomically admit a request or refuse it during/pending maintenance."""
        with self._maintenance_guard:
            if self._maintenance or self._maintenance_pending:
                return False
            self._request_count += 1
            return True

    def leave_request(self):
        with self._maintenance_guard:
            self._request_count -= 1
            self._maintenance_guard.notify_all()

    def reserve_maintenance(self):
        """Close admission before the control request itself leaves dispatch."""
        with self._maintenance_guard:
            if self._maintenance or self._maintenance_pending:
                return False
            self._maintenance_pending = True
            return True

    def cancel_maintenance_reservation(self):
        with self._maintenance_guard:
            if not self._maintenance:
                self._maintenance_pending = False
                self._maintenance_guard.notify_all()

    def wait_for_requests(self, timeout=30):
        with self._maintenance_guard:
            return self._maintenance_guard.wait_for(
                lambda: self._request_count == 0, timeout=max(0, timeout)
            )

    def begin_maintenance(self):
        """One-way internal reservation after request admission has drained."""
        with self._maintenance_guard:
            thread = self.agent_runner.thread
            if (self._maintenance or self._request_count or self.active
                    or (thread is not None and thread.is_alive())):
                return False
            self._maintenance = True
            self._maintenance_pending = False
            return True

    def shutdown_for_maintenance(self, serve_thread, backup_stop, backup_thread,
                                 *, bridge_stop=None, bridge_thread=None):
        """Called only by a local lifecycle owner, not a request handler.

        Reserve the gate before requesting a transport drain. All supplied
        threads are owned by the caller. A partial stop is never quiescent.
        """
        current = threading.current_thread()
        if (serve_thread is current or backup_thread is current
                or not serve_thread.is_alive()
                or (bridge_stop is None) != (bridge_thread is None)):
            return {"state": "not_ready"}
        if bridge_thread is not None and (
                bridge_thread in (current, serve_thread, backup_thread)
                or not bridge_thread.is_alive()):
            return {"state": "not_ready"}
        if not self.begin_maintenance():
            return {"state": "busy"}
        try:
            if bridge_thread is not None:
                bridge_stop.set()
                bridge_thread.join(timeout=10)
                if bridge_thread.is_alive():
                    return {"state": "not_quiescent"}
            backup_stop.set()
            self.shutdown()
            serve_thread.join(timeout=5)
            self.server_close()
            backup_thread.join(timeout=15)
        except Exception:
            return {"state": "not_quiescent"}
        workers = (serve_thread, backup_thread, bridge_thread,
                   self.agent_runner.thread, self.curator.worker,
                   self.knowledge.thread, self.summaries.thread,
                   self.semantic.worker)
        if any(thread is not None and thread.is_alive() for thread in workers):
            return {"state": "not_quiescent"}
        return {"state": "quiescent"}

    def server_close(self):
        if hasattr(self,"curator"):
            self.curator.close()
        if hasattr(self,"knowledge"):
            self.knowledge.close()
        if hasattr(self,"summaries"):
            self.summaries.close()
        if hasattr(self, "semantic"):
            self.semantic.close()
        super().server_close()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"

    def acquire(self, chat_id):
        with self.guard:
            if chat_id in self.active:
                raise RequestError(409, "Этот чат уже генерирует ответ")
            self.active.add(chat_id)
            self.background_policy.note_foreground()

    def release(self, chat_id):
        with self.guard:
            self.active.discard(chat_id)
            self.background_policy.note_foreground()

    def ensure_idle(self, chat_id):
        if chat_id in self.active:
            raise RequestError(409, "Сначала останови текущую генерацию")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def header(self, status, content_type, length=None):
        self.send_response(status)
        headers = {
            "Content-Type": content_type,
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
        }
        for key, value in headers.items():
            self.send_header(key, value)
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.end_headers()

    def json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.header(status, "application/json; charset=utf-8", len(body))
        self.wfile.write(body)

    def check_host(self):
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            raise RequestError(403, "Неверный Host")

    def body(self):
        if self.headers.get("Origin") != self.server.url or self.headers.get("X-Eidrum-Token") != self.server.token:
            raise RequestError(403, "Запрос не авторизован")
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            raise RequestError(415, "Требуется JSON")
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= MAX_BODY:
                raise RequestError(413, "Запрос слишком большой")
            data = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(data, dict):
                raise ValueError()
            return data
        except (ValueError, TypeError):
            raise RequestError(400, "Некорректный JSON")

    def text(self, data, key, default="", limit=10000):
        value = data.get(key, default)
        if not isinstance(value, str) or len(value) > limit:
            raise RequestError(400, f"Некорректное поле: {key}")
        return value

    def memory_mode(self, data, default=None):
        value = data.get("memory_mode", default)
        if value is None and "memory_mode" not in data:
            return None
        try:
            return Store.validate_memory_mode(value)
        except ValueError as exc:
            raise RequestError(400, str(exc))

    def memory_scope(self, data):
        value = data.get("persona_id")
        if value is None:
            return None, ""
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 2**63 - 1:
            raise RequestError(400, "Некорректная область памяти")
        try:
            return value, self.server.store.memory_scope_name(value)
        except KeyError as exc:
            raise RequestError(404, str(exc))

    def persona_reference(self, data):
        if "persona_profile_id" not in data:
            return None
        value = data["persona_profile_id"]
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 2**63 - 1:
            raise RequestError(400, "Некорректный персонаж")
        if "persona" in data:
            raise RequestError(400, "Выбери персонажа или укажи собственную инструкцию, не оба варианта")
        return value

    def project_reference(self, data):
        value = data.get("project_id")
        if value is not None:
            if type(value) is not int or not 1 <= value <= 2**63-1:
                raise RequestError(400, "Некорректный проект")
            try:
                self.server.store.get_project(value)
            except KeyError:
                raise RequestError(404, "Проект не найден")
        return value

    def project_filter(self, default=UNSET):
        query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        if "project_id" not in query:
            return default
        raw = query["project_id"][0]
        if raw == "none":
            return None
        try:
            return self.project_reference({"project_id": int(raw)})
        except ValueError:
            raise RequestError(400, "Некорректный проект")

    def project_workspace(self):
        try:
            return workspace_for_project(self.server.store.path.parent / "agent_workspace", self.project_filter(None))
        except ValueError as exc:
            raise RequestError(400, str(exc))

    def handle_api(self, method):
        self.check_host()
        path = urlsplit(self.path).path
        if method == "POST" and path == "/api/admin/maintenance":
            if (self.client_address[0] != "127.0.0.1"
                    or self.headers.get("X-Eidrum-Control-Token") != self.server.control_token):
                raise RequestError(403, "CONTROL authorization required")
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                raise RequestError(415, "JSON required")
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 1024:
                    raise ValueError()
                command = json.loads(self.rfile.read(length))
            except (ValueError, TypeError, json.JSONDecodeError):
                raise RequestError(400, "Invalid maintenance request")
            if command != {"action": "prepare"}:
                raise RequestError(400, "Unsupported maintenance action")
            owner = self.server.lifecycle_owner
            if owner is None or not owner.request_maintenance():
                raise RequestError(409, "Maintenance is unavailable or already pending")
            self.json({"accepted": True, "state": "draining"}, 202)
            return
        if method == "GET" and path in ASSETS:
            filename, ctype = ASSETS[path]
            body = (WEB / filename).read_bytes()
            self.header(200, ctype, len(body))
            self.wfile.write(body)
            return
        if method == "GET" and path == "/api/bootstrap":
            default_profile = self.server.store.default_persona()
            self.json({"token": self.server.token, "default_persona": DEFAULT_PERSONA,
                       "default_persona_id": default_profile["id"], "default_persona_name": default_profile["name"],
                       "chats": self.server.store.list_chats(), "projects": self.server.store.list_projects()})
            return



        project_match = re.fullmatch(r"/api/projects(?:/(\d+)(?:/(archive|restore))?)?", path)
        if project_match:
            if self.headers.get("X-Eidrum-Token") != self.server.token:
                raise RequestError(403, "Запрос не авторизован")
            project_id = int(project_match[1]) if project_match[1] else None
            action = project_match[2]
            try:
                if method == "GET" and not action:
                    self.json(self.server.store.get_project(project_id) if project_id else
                              {"projects": self.server.store.list_projects()})
                elif method == "POST" and action:
                    if self.body().get("confirm") is not True:
                        raise RequestError(400, "Подтверди изменение статуса проекта")
                    self.json(self.server.store.archive_project(project_id, archive=action=="archive"))
                elif (method == "POST" and project_id is None) or (method == "PATCH" and project_id and not action):
                    data = self.body()
                    old = self.server.store.get_project(project_id) if project_id else {}
                    self.json(self.server.store.save_project(
                        self.text(data,"name",old.get("name",""),limit=100),
                        self.text(data,"description",old.get("description",""),limit=3000),
                        self.text(data,"instructions",old.get("instructions",""),limit=3000),
                        project_id), 200 if project_id else 201)
                else:
                    raise RequestError(405, "Метод не поддерживается")
            except KeyError as exc:
                raise RequestError(404, str(exc))
            except ValueError as exc:
                raise RequestError(400, str(exc))
            return
        move_match = re.fullmatch(r"/api/(chats/([a-f0-9]{32})|memory/(\d+)|agent/tasks/(\d+))/project", path)
        if move_match and method == "POST":
            data = self.body()
            if data.get("confirm") is not True or "project_id" not in data:
                raise RequestError(400, "Подтверди перенос и выбери проект")
            project_id = self.project_reference(data)
            try:
                if move_match[2]:
                    with self.server.guard:
                        self.server.ensure_idle(move_match[2])
                        result = self.server.store.move_chat_to_project(move_match[2],project_id)
                elif move_match[3]:
                    result = self.server.store.move_memory_to_project(int(move_match[3]),project_id)
                else:
                    task_id = int(move_match[4])
                    with self.server.agent_runner.external_edit(task_id):
                        result = self.server.store.move_task_to_project(task_id,project_id)
                self.json(result)
            except KeyError as exc:
                raise RequestError(404, str(exc))
            except (ValueError,RuntimeError) as exc:
                raise RequestError(409, str(exc))
            return

        if path == "/api/image/generate" and method == "POST":
            data = self.body()
            prompt = self.text(data, "prompt", limit=5000).strip()
            negative = self.text(data, "negative", limit=2000).strip()
            width = data.get("width", 512)
            height = data.get("height", 512)
            steps = data.get("steps", 20)
            reference = None
            encoded_reference = self.text(data, "reference", limit=12 * 1024 * 1024)
            extension = self.text(data, "reference_extension", ".png", limit=8).lower()
            denoise = data.get("denoise", 0.55)
            if encoded_reference:
                if extension not in (".png", ".jpg", ".jpeg", ".webp"):
                    raise RequestError(400, "Референс должен быть PNG, JPG или WEBP")
                try:
                    ref_bytes = base64.b64decode(encoded_reference, validate=True)
                except Exception:
                    raise RequestError(400, "Некорректный файл-референс")
                if not ref_bytes or len(ref_bytes) > 8 * 1024 * 1024:
                    raise RequestError(413, "Референс пустой или превышает 8 МБ")
                reference = (ref_bytes, extension)
            if not prompt:
                raise RequestError(400, "Опиши изображение")
            if width not in (512, 640, 768) or height not in (512, 640, 768):
                raise RequestError(400, "Разрешение должно быть 512, 640 или 768")
            if not isinstance(steps, int) or not 5 <= steps <= 30:
                raise RequestError(400, "Количество шагов должно быть от 5 до 30")
            if not isinstance(denoise, (int, float)) or isinstance(denoise, bool) or not 0.2 <= denoise <= 0.85:
                raise RequestError(400, "Сила изменения референса должна быть от 0.2 до 0.85")
            try:
                from .image import generate_image
                root = self.server.store.path.parent.parent
                with self.server.gpu_lock:
                    result = generate_image(root, self.server.store.path.parent / "generated",
                                            prompt, negative, width, height, steps, reference, denoise)
            except Exception as exc:
                raise RequestError(503, "Генерация изображений: " + str(exc))
            self.json(result)
            return
        if path == "/api/voice/transcribe" and method == "POST":
            data = self.body()
            encoded = self.text(data, "data", limit=28 * 1024 * 1024)
            mime = self.text(data, "mime", "audio/webm", limit=100)
            try:
                audio = base64.b64decode(encoded, validate=True)
            except Exception:
                raise RequestError(400, "Некорректная аудиозапись")
            if not audio or len(audio) > 20 * 1024 * 1024:
                raise RequestError(413, "Аудиозапись пустая или превышает 20 МБ")
            suffix = {"audio/webm": ".webm", "audio/wav": ".wav", "audio/mpeg": ".mp3",
                      "audio/mp4": ".mp4", "audio/ogg": ".ogg", "audio/x-m4a": ".m4a"}.get(mime.split(";")[0], ".webm")
            try:
                from .voice import transcribe
                model_dir = voice_model_path(Path(__file__).resolve().parent.parent)
                result = transcribe(audio, suffix, model_dir)
            except ImportError:
                raise RequestError(503, "Модуль распознавания речи не установлен")
            except Exception as exc:
                raise RequestError(500, "Ошибка распознавания речи: " + str(exc))
            self.json(result)
            return
        if path == "/api/workspace" and method == "GET":
            if self.headers.get("X-Eidrum-Token") != self.server.token:
                raise RequestError(403, "Запрос не авторизован")
            workspace = self.project_workspace()
            files = []
            if workspace.exists():
                for item in sorted(workspace.iterdir(), key=lambda entry: entry.stat().st_mtime, reverse=True):
                    if not item.is_symlink() and item.is_file() and item.suffix.lower() in {".md", ".txt", ".json", ".csv"}:
                        files.append({"name": item.name, "size": item.stat().st_size,
                                      "updated": item.stat().st_mtime})
            self.json({"files": files})
            return
        workspace_match = re.fullmatch(r"/api/workspace/([^/]+)", path)
        if workspace_match and method == "GET":
            if self.headers.get("X-Eidrum-Token") != self.server.token:
                raise RequestError(403, "Запрос не авторизован")
            filename = unquote(workspace_match.group(1))
            if Path(filename).name != filename or Path(filename).suffix.lower() not in {".md", ".txt", ".json", ".csv"}:
                raise RequestError(400, "Недопустимое имя файла")
            target = self.project_workspace() / filename
            if target.is_symlink() or not target.is_file() or target.stat().st_size > 50000:
                raise RequestError(404, "Материал не найден")
            self.json({"name": filename, "content": target.read_text(encoding="utf-8", errors="replace")})
            return
        if path == "/api/agent/runner" and method == "GET":
            if self.headers.get("X-Eidrum-Token") != self.server.token:
                raise RequestError(403, "Запрос не авторизован")
            self.json(self.server.agent_runner.snapshot())
            return
        run_match = re.fullmatch(r"/api/agent/tasks/(\d+)/(run|pause)", path)
        if run_match and method == "POST":
            data = self.body()
            task_id = int(run_match.group(1))
            action = run_match.group(2)
            try:
                if action == "run":
                    result = self.server.agent_runner.start(
                        task_id, self.text(data, "model", limit=200).strip(),
                        self.text(data, "critic_model", limit=200).strip() or None
                    )
                else:
                    result = self.server.agent_runner.pause(task_id)
                self.json(result, 202)
            except KeyError as exc:
                raise RequestError(404, str(exc))
            except ValueError as exc:
                raise RequestError(400, str(exc))
            except RuntimeError as exc:
                raise RequestError(409, str(exc))
            return
        if path == "/api/agent/decompose" and method == "POST":
            if self.headers.get("X-Eidrum-Token") != self.server.token:
                raise RequestError(403, "Запрос не авторизован")
            data = self.body()
            objective = self.text(data, "objective", limit=4000).strip()
            model = self.text(data, "model", limit=200).strip()
            if not objective or not model:
                raise RequestError(400, "Нужны цель задачи и выбранная модель")
            if model not in self.server.provider.models():
                raise RequestError(400, "Модель не установлена")
            messages = [
                {"role": "system", "content": (
                    "Разбей цель пользователя на последовательные, конкретные и проверяемые этапы. "
                    "Не выполняй задачу, только составь план. Учитывай ограничения локального агента: "
                    "он умеет читать файлы проекта, проверять системные показатели, считать и создавать "
                    "новые MD/TXT/JSON/CSV в изолированной рабочей папке; он не запускает shell-команды "
                    "и не изменяет исходники. Верни строго JSON-объект вида "
                    '{"steps":["этап 1","этап 2"]}. От 2 до 12 этапов, каждый до 240 символов.'
                )},
                {"role": "user", "content": objective}
            ]
            try:
                with self.server.gpu_lock:
                    stream = self.server.provider.stream(model, messages)
                    parts = []
                    try:
                        for chunk in stream:
                            content = chunk.get("message", {}).get("content", "")
                            if content:
                                parts.append(content)
                            if chunk.get("done"):
                                break
                    finally:
                        stream.close()
                raw = "".join(parts).strip()
                if raw.startswith("```"):
                    raw = re.sub(r"^\`\`\`(?:json)?\\s*|\\s*\`\`\`$", "", raw, flags=re.IGNORECASE)
                result = json.loads(raw)
                steps = result.get("steps") if isinstance(result, dict) else None
                if not isinstance(steps, list) or not 2 <= len(steps) <= 12 or any(
                    not isinstance(item, str) or not item.strip() or len(item) > 240 for item in steps
                ):
                    raise ValueError("Модель вернула некорректный план")
                self.json({"steps": [item.strip() for item in steps]})
            except (ValueError, TypeError, json.JSONDecodeError):
                raise RequestError(502, "Не удалось получить корректный план. Попробуй другую модель.")
            return
        if path == "/api/agent/profiles" and method in ("GET", "PUT"):
            if self.headers.get("X-Eidrum-Token") != self.server.token:
                raise RequestError(403, "Запрос не авторизован")
            if method == "GET":
                self.json({"profiles": self.server.store.list_agent_profiles()})
                return
            data = self.body()
            profiles = data.get("profiles")
            if not isinstance(profiles, list):
                raise RequestError(400, "Нужен список профилей")
            installed = set(self.server.provider.models())
            for profile in profiles:
                if not isinstance(profile, dict):
                    raise RequestError(400, "Некорректный профиль")
                model = profile.get("model", "")
                if model and model not in installed:
                    raise RequestError(400, "Модель профиля не установлена: " + str(model)[:200])
            try:
                self.json({"profiles": self.server.store.save_agent_profiles(profiles)})
            except ValueError as exc:
                raise RequestError(400, str(exc))
            return
        if path == "/api/agent/tasks" and method in ("GET", "POST"):
            if self.headers.get("X-Eidrum-Token") != self.server.token:
                raise RequestError(403, "Запрос не авторизован")
            if method == "GET":
                self.json({"tasks": self.server.store.list_agent_tasks(project_id=self.project_filter())})
                return
            data = self.body()
            title = self.text(data, "title", limit=120).strip()
            objective = self.text(data, "objective", limit=4000).strip()
            steps = data.get("steps")
            try:
                self.json(self.server.store.create_agent_task(title, objective, steps, project_id=self.project_reference(data)), 201)
            except ValueError as exc:
                raise RequestError(400, str(exc))
            return
        journal_match = re.fullmatch(r"/api/agent/tasks/(\d+)/events", path)
        if journal_match and method == "GET":
            if self.headers.get("X-Eidrum-Token") != self.server.token:
                raise RequestError(403, "Запрос не авторизован")
            query = parse_qs(urlsplit(self.path).query)
            try:
                limit = int(query.get("limit", ["100"])[0])
                before = int(query["before"][0]) if "before" in query else None
                if not 1 <= limit <= 200 or (before is not None and before <= 0):
                    raise ValueError()
                self.json(self.server.store.list_agent_events(int(journal_match.group(1)), limit, before))
            except ValueError:
                raise RequestError(400, "Некорректная страница журнала")
            except KeyError as exc:
                raise RequestError(404, str(exc))
            return
        agent_task_match = re.fullmatch(r"/api/agent/tasks/(\d+)", path)
        if agent_task_match and method in ("PATCH", "DELETE"):
            if self.headers.get("X-Eidrum-Token") != self.server.token:
                raise RequestError(403, "Запрос не авторизован")
            task_id = int(agent_task_match.group(1))
            if method == "DELETE":
                self.body()
                try:
                    with self.server.agent_runner.external_edit(task_id):
                        self.server.store.delete_agent_task(task_id)
                except RuntimeError as exc:
                    raise RequestError(409, str(exc))
                except KeyError as exc:
                    raise RequestError(404, str(exc))
                self.json({"ok": True})
            else:
                data = self.body()
                status = data.get("status")
                step_index = data.get("step_index")
                step_status = data.get("step_status")
                note = data.get("note")
                assigned_role = data.get("assigned_role")
                if "assigned_role" in data and not isinstance(assigned_role, str):
                    raise RequestError(400, "Некорректная роль специалиста")
                if status is not None and not isinstance(status, str):
                    raise RequestError(400, "Некорректный статус задачи")
                if step_index is not None and (not isinstance(step_index, int) or isinstance(step_index, bool)):
                    raise RequestError(400, "Некорректный индекс шага")
                if step_status is not None and not isinstance(step_status, str):
                    raise RequestError(400, "Некорректный статус шага")
                if note is not None and not isinstance(note, str):
                    raise RequestError(400, "Некорректная заметка")
                try:
                    with self.server.agent_runner.external_edit(task_id):
                        updated = self.server.store.update_agent_task(
                            task_id, status, step_index, step_status, note, assigned_role=assigned_role
                        )
                    self.json(updated)
                except RuntimeError as exc:
                    raise RequestError(409, str(exc))
                except KeyError as exc:
                    raise RequestError(404, str(exc))
                except ValueError as exc:
                    raise RequestError(400, str(exc))
            return
        if path == "/api/tools/status" and method == "GET":
            if self.headers.get("X-Eidrum-Token") != self.server.token:
                raise RequestError(403, "Запрос не авторизован")
            try:
                import psutil
                memory = psutil.virtual_memory()
                root_disk = psutil.disk_usage(str(self.server.store.path.parent))
                network_before = psutil.net_io_counters()
                time.sleep(0.3)
                network_after = psutil.net_io_counters()
                sent_rate = max(0, network_after.bytes_sent - network_before.bytes_sent) / 0.3
                received_rate = max(0, network_after.bytes_recv - network_before.bytes_recv) / 0.3
                self.json({
                    "platform": platform.platform(),
                    "cpu_percent": psutil.cpu_percent(interval=0.15),
                    "memory": {"total": memory.total, "used": memory.used, "percent": memory.percent},
                    "disk": {"total": root_disk.total, "used": root_disk.used, "free": root_disk.free,
                             "percent": root_disk.percent},
                    "uptime_seconds": int(time.time() - psutil.boot_time()),
                    "network": {"sent": network_after.bytes_sent, "received": network_after.bytes_recv,
                                "sent_bytes_per_second": sent_rate, "received_bytes_per_second": received_rate},
                })
            except ImportError: