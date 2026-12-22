"""Sandboxed tools with narrowly scoped, create-only workspace artifact writes."""
import ast
import hashlib
import math
import os
import re
import platform
import time
from pathlib import Path


AGENT_TOOL_DEFINITIONS = [
    {"type": "function", "function": {"name": "get_system_status",
     "description": "Получить текущие показатели CPU, RAM, диска, аптайма и сетевого трафика компьютера. Только чтение.",
     "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "list_processes",
     "description": "Показать процессы Windows с наибольшим потреблением оперативной памяти. Только чтение.",
     "parameters": {"type": "object", "properties": {
       "limit": {"type": "integer", "minimum": 1, "maximum": 20}}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "search_project_files",
     "description": "Найти текст в исходниках и документации проекта EIDRUM. Скрытые, системные и секретные каталоги исключены. Только чтение.",
     "parameters": {"type": "object", "properties": {
       "query": {"type": "string", "minLength": 2, "maxLength": 100},
       "limit": {"type": "integer", "minimum": 1, "maximum": 20}},
       "required": ["query"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "read_project_file",
     "description": "Прочитать текстовый файл внутри проекта EIDRUM. Путь должен быть относительным. Для больших файлов укажи start_line и line_count. Секретные файлы и каталоги недоступны. Только чтение.",
     "parameters": {"type": "object", "properties": {
       "path": {"type": "string", "minLength": 1, "maxLength": 240},
       "start_line": {"type": "integer", "minimum": 1},
       "line_count": {"type": "integer", "minimum": 1, "maximum": 300}},
       "required": ["path"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "list_workspace_files",
     "description": "Показать созданные ранее материалы агента в изолированной рабочей папке.",
     "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "read_workspace_file",
     "description": "Прочитать ранее созданный материал из изолированной рабочей папки агента. Только чтение.",
     "parameters": {"type": "object", "properties": {
       "filename": {"type": "string", "minLength": 1, "maxLength": 100}},
       "required": ["filename"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "create_workspace_file",
     "description": "Создать новый отчёт, заметку или план в изолированной папке data/agent_workspace. Разрешены только MD, TXT, JSON и CSV. Существующие файлы не перезаписываются. Исходники проекта и настройки недоступны для записи.",
     "parameters": {"type": "object", "properties": {
       "filename": {"type": "string", "minLength": 1, "maxLength": 100},
       "content": {"type": "string", "minLength": 1, "maxLength": 50000}},
       "required": ["filename", "content"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "calculate",
     "description": "Выполнить безопасный арифметический расчёт без доступа к Python, ОС или сети.",
     "parameters": {"type": "object", "properties": {
       "expression": {"type": "string", "minLength": 1, "maxLength": 160}},
       "required": ["expression"], "additionalProperties": False}}},    {"type": "function", "function": {"name": "create_agent_task",
     "description": "Сохранить многоэтапный план задачи в постоянном хранилище EIDRUM. Создаёт план, но не запускает скрытую фоновую работу.",
     "parameters": {"type": "object", "properties": {
       "title": {"type": "string", "minLength": 1, "maxLength": 120},
       "objective": {"type": "string", "minLength": 1, "maxLength": 4000},
       "steps": {"type": "array", "minItems": 1, "maxItems": 20,
                 "items": {"type": "string", "minLength": 1, "maxLength": 240}}},
       "required": ["title", "objective", "steps"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "list_agent_tasks",
     "description": "Получить сохранённые планы, статусы и прогресс задач EIDRUM для возобновления работы.",
     "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "update_agent_task",
     "description": "Обновить статус задачи или отдельного шага, сохранить заметку о результате/точке остановки.",
     "parameters": {"type": "object", "properties": {
       "task_id": {"type": "integer", "minimum": 1},
       "status": {"type": "string", "enum": ["planned", "active", "paused", "completed", "failed"]},
       "step_index": {"type": "integer", "minimum": 0, "maximum": 19},
       "step_status": {"type": "string", "enum": ["pending", "in_progress", "completed", "blocked"]},
       "note": {"type": "string", "maxLength": 1000}},
       "required": ["task_id"], "additionalProperties": False}}}]



def infer_project_search(prompt):
    """Turn explicit project/source-code search requests into a deterministic read-only preflight."""
    if not re.search(r"(найди|найти|поиск|поищи|find|search|locate)", prompt, re.IGNORECASE):
        return None
    if not re.search(r"(проект|исходник|репозитор|код|файл|source|repository|repo)", prompt, re.IGNORECASE):
        return None
    if re.search(r"(не\s+(?:ищи|искать|поищи)|don't\s+search|без\s+поиска)", prompt, re.IGNORECASE):
        return None
    quoted = re.search(r"""["']([^"'\n]{2,100})["']""", prompt)
    identifier = re.search(r"\b[A-Z][A-Z0-9_]{2,}\b", prompt)
    if identifier:
        query = identifier.group(0)
    elif quoted:
        query = quoted.group(1)
    else:
        match = re.search(r"(?:найди|найти|поищи|find|search)\s+([\w.-]{2,100})", prompt, re.IGNORECASE)
        if not match:
            return None
        query = match.group(1)
        if query.lower() in {"в","по","исходниках","проекте","файле","коде","the","in","project","source"}:
            return None
    return {"query": query[:100], "limit": 10}


def _safe_calculate(expression):
    operators = {ast.Add: lambda a,b: a+b, ast.Sub: lambda a,b: a-b,
                 ast.Mult: lambda a,b: a*b, ast.Div: lambda a,b: a/b,
                 ast.FloorDiv: lambda a,b: a//b, ast.Mod: lambda a,b: a%b,
                 ast.Pow: lambda a,b: a**b}
    unary = {ast.UAdd: lambda a:+a, ast.USub: lambda a:-a}
    tree = ast.parse(expression, mode="eval")
    def visit(node):
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int,float)) and not isinstance(node.value,bool):
            value = node.value
        elif isinstance(node, ast.BinOp) and type(node.op) in operators:
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 12:
                raise ValueError("Степень ограничена значением 12")
            value = operators[type(node.op)](left, right)
        elif isinstance(node, ast.UnaryOp) and type(node.op) in unary:
            value = unary[type(node.op)](visit(node.operand))
        else:
            raise ValueError("Разрешены только числа и арифметические операции")
        if not math.isfinite(float(value)) or abs(value) > 1e100:
            raise ValueError("Результат выходит за безопасный диапазон")
        return value
    return visit(tree)


def execute_agent_tool(name, arguments, project_root, workspace_root=None, store=None, chat=None):
    if not isinstance(arguments, dict):
        return {"error": "Аргументы инструмента должны быть объектом"}
    try:
        if name in {"list_workspace_files", "read_workspace_file"}:
            workspace = Path(workspace_root) if workspace_root else (
                Path(project_root) / "data" / "agent_workspace"
            )
            if workspace.is_symlink():
                raise ValueError("Рабочая папка агента не может быть символической ссылкой")
            if not workspace.exists():
                return {"files": []} if name == "list_workspace_files" else {"error": "Материал не найден"}
            if name == "list_workspace_files":
                files = []
                for item in sorted(workspace.iterdir(), key=lambda entry: entry.name.casefold()):
                    if item.is_symlink() or not item.is_file() or item.suffix.lower() not in {".md", ".txt", ".json", ".csv"}:
                        continue
                    files.append({"filename": item.name, "bytes": item.stat().st_size,
                                  "updated": item.stat().st_mtime})
                    if len(files) >= 100:
                        break
                return {"files": files}
            filename = arguments.get("filename")
            if not isinstance(filename, str) or not filename or len(filename) > 100 or Path(filename).name != filename:
                raise ValueError("Некорректное имя файла")
            if Path(filename).suffix.lower() not in {".md", ".txt", ".json", ".csv"}:
                raise ValueError("Тип файла не разрешён")
            target = workspace / filename
            if target.is_symlink() or not target.is_file() or target.stat().st_size > 50000:
                raise ValueError("Материал не найден или превышает 50 КБ")
            if not target.resolve().is_relative_to(workspace.resolve()):
                raise ValueError("Путь находится за пределами рабочей папки агента")
            return {"filename": filename, "content": target.read_text(encoding="utf-8", errors="replace")}
        if name == "create_workspace_file":
            filename = arguments.get("filename")
            content = arguments.get("content")
            if not isinstance(filename, str) or not filename or len(filename) > 100:
                raise ValueError("Некорректное имя файла")
            if Path(filename).name != filename or any(char in filename for char in (chr(47), chr(92), chr(58), chr(0))):
                raise ValueError("Разрешено только имя файла без пути")
            extension = Path(filename).suffix.lower()
            if extension not in {".md", ".txt", ".json", ".csv"}:
                raise ValueError("Разрешены только MD, TXT, JSON и CSV")
            if not isinstance(content, str) or not content.strip() or len(content) > 50000:
                raise ValueError("Содержимое должно быть непустым и не превышать 50 КБ")
            workspace = Path(workspace_root) if workspace_root else (
                Path(project_root) / "data" / "agent_workspace"
            )
            workspace = workspace.absolute()
            workspace.mkdir(parents=True, exist_ok=True)
            if workspace.is_symlink():
                raise ValueError("Рабочая папка агента не может быть символической ссылкой")
            target = workspace / filename
            if target.is_symlink():
                raise ValueError("Создание поверх символической ссылки запрещено")
            if not target.resolve().is_relative_to(workspace.resolve()):
                raise ValueError("Путь находится за пределами рабочей папки агента")
            try:
                with target.open("x", encoding="utf-8", newline="") as handle:
                    handle.write(content)
            except FileExistsError:
                raise ValueError("Файл уже существует; перезапись запрещена")
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
            return {"created": True, "path": "agent_workspace/" + filename,
                    "bytes": target.stat().st_size, "sha256": digest}
        if name in {"create_agent_task", "list_agent_tasks", "update_agent_task"}:
            if store is None:
                raise ValueError("Хранилище задач недоступно")
            if name == "create_agent_task":
                title = arguments.get("title")
                objective = arguments.get("objective")
                steps = arguments.get("steps")
                if not isinstance(title, str) or not isinstance(objective, str):
                    raise ValueError("Название и цель должны быть текстом")
                return store.create_agent_task(title, objective, steps, project_id=chat.get("project_id") if chat else None, recall_scope=store.recall_scope(chat) if chat else 0, origin_chat=chat.get("id") if chat else None)
            if name == "list_agent_tasks":
                return {"tasks": store.list_agent_tasks(chat=chat)}
            task_id = arguments.get("task_id")
            if not isinstance(task_id, int) or isinstance(task_id, bool) or task_id < 1:
                raise ValueError("Некорректный ID задачи")
            status = arguments.get("status")
            step_index = arguments.get("step_index")
            step_status = arguments.get("step_status")
            note = arguments.get("note")
            if status is not None and not isinstance(status, str):
                raise ValueError("Некорректный статус задачи")
            if step_index is not None and (not isinstance(step_index, int) or isinstance(step_index, bool)):
                raise ValueError("Некорректный индекс шага")
            if step_status is not None and not isinstance(step_status, str):
                raise ValueError("Некорректный статус шага")
            if note is not None and not isinstance(note, str):
                raise ValueError("Заметка должна быть текстом")
            return store.update_agent_task(task_id, status, step_index, step_status, note, chat=chat)
        if name == "calculate":
            expression = arguments.get("expression")
            if not isinstance(expression, str) or len(expression) > 160:
                raise ValueError("Некорректное выражение")
            return {"expression": expression, "result": _safe_calculate(expression)}
        if name == "get_system_status":
            import psutil
            memory = psutil.virtual_memory()
            disk = psutil.disk_usage(str(project_root))
            before = psutil.net_io_counters()
            time.sleep(0.3)
            after = psutil.net_io_counters()
            return {"platform": platform.platform(), "cpu_percent": psutil.cpu_percent(interval=0.15),
                    "ram_total": memory.total, "ram_used": memory.used, "ram_percent": memory.percent,
                    "disk_total": disk.total, "disk_free": disk.free, "disk_percent": disk.percent,
                    "network_sent_bytes_per_second": max(0, after.bytes_sent-before.bytes_sent)/0.3,
                    "network_received_bytes_per_second": max(0, after.bytes_recv-before.bytes_recv)/0.3,
                    "uptime_seconds": int(time.time()-psutil.boot_time())}
        if name == "list_processes":
            import psutil
            limit = arguments.get("limit", 10)
            if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 20:
                raise ValueError("limit должен быть от 1 до 20")
            processes = []
            for process in psutil.process_iter(["pid","name","memory_info"]):
                try:
                    info = process.info
                    processes.append({"pid": info["pid"], "name": info.get("name") or "—",
                                      "ram_bytes": info["memory_info"].rss if info.get("memory_info") else 0})
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
            return {"processes": sorted(processes,key=lambda item:item["ram_bytes"],reverse=True)[:limit]}
        root = Path(project_root).resolve()
        if name in ("search_project_files", "read_project_file"):
            excluded = {".git",".venv","venv","node_modules","__pycache__","data","tools",
                        ".idea",".vscode","backups","secrets","credentials"}
            allowed = {".py",".md",".txt",".json",".toml",".yaml",".yml",".js",".css",".html",
                       ".cmd",".bat",".ps1",".sql",".ini",".cfg"}
            def safe_path(candidate):
                resolved = candidate.resolve()
                if not resolved.is_relative_to(root):
                    raise ValueError("Путь находится за пределами проекта")
                relative = resolved.relative_to(root)
                if any(part.lower() in excluded or part.startswith(".") for part in relative.parts):
                    raise ValueError("Доступ к этому каталогу запрещён")
                lowered_name = resolved.name.lower()
                if any(marker in lowered_name for marker in ("secret","credential","token","password","passwd","private_key")) or resolved.suffix.lower() in {".pem",".key",".p12",".pfx"}:
                    raise ValueError("Доступ к секретным файлам запрещён")
                return resolved
            if name == "read_project_file":
                relative = arguments.get("path")
                if not isinstance(relative,str) or not relative or len(relative)>240:
                    raise ValueError("Некорректный путь")
                path = safe_path(root / relative)
                if not path.is_file() or path.suffix.lower() not in allowed:
                    raise ValueError("Разрешено читать только обычные текстовые файлы проекта")
                if "start_line" in arguments or "line_count" in arguments:
                    start, count = arguments.get("start_line",1), arguments.get("line_count",100)
                    if type(start) is not int or type(count) is not int or start<1 or not 1<=count<=300:
                        raise ValueError("Некорректный диапазон строк")
                    if path.stat().st_size > 500_000:
                        raise ValueError("Файл превышает лимит 500 КБ")
                    lines = path.read_text(encoding="utf-8-sig",errors="replace").splitlines(keepends=True)
                    content = "".join(lines[start-1:start-1+count])
                    if len(content.encode("utf-8")) > 100_000:
                        raise ValueError("Выбранный диапазон превышает 100 КБ; сократи диапазон")
                    return {"path":path.relative_to(root).as_posix(),"content":content,
                            "start_line":start,"end_line":min(start+count-1,len(lines)),
                            "total_lines":len(lines)}
                if path.stat().st_size > 100_000:
                    raise ValueError("Файл превышает лимит 100 КБ")
                return {"path": path.relative_to(root).as_posix(),
                        "content": path.read_text(encoding="utf-8-sig",errors="replace")}
            query = arguments.get("query")
            limit = arguments.get("limit",10)
            if not isinstance(query,str) or len(query)<2 or len(query)>100:
                raise ValueError("Поисковый запрос должен содержать 2–100 символов")
            if not isinstance(limit,int) or isinstance(limit,bool) or not 1<=limit<=20:
                raise ValueError("limit должен быть от 1 до 20")
            results=[]
            for current_dir, directories, filenames in os.walk(root):
                directories[:] = [name for name in directories
                                  if name.lower() not in excluded and not name.startswith(".")]
                for filename in filenames:
                    if len(results) >= limit:
                        break
                    path = Path(current_dir) / filename
                    try:
                        if path.suffix.lower() not in allowed:
                            continue
                        safe = safe_path(path)
                        if safe.stat().st_size > 500_000:
                            continue
                        content = safe.read_text(encoding="utf-8-sig", errors="replace")
                        position = content.casefold().find(query.casefold())
                        if position >= 0:
                            line = content.count("\n", 0, position) + 1
                            snippet = content[max(0, position-80):position+len(query)+120].replace("\n", " ")
                            results.append({"path": safe.relative_to(root).as_posix(),
                                            "line": line, "snippet": snippet})
                    except (OSError, UnicodeError, ValueError):
                        continue
                if len(results) >= limit:
                    break
            return {"query":query,"results":results}
        return {"error":"Инструмент не найден"}
    except Exception as exc:
        return {"error":str(exc)[:500]}

