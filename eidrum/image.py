"""Local ComfyUI image generation adapter."""
import base64
import json
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

BASE = "http://127.0.0.1:8188"
_LOCK = threading.Lock()
_PROCESS = None


def _request(path, payload=None, timeout=30):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(BASE + path, data=data,
                                    headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def ensure_server(root):
    global _PROCESS
    try:
        _request("/system_stats", timeout=2)
        return
    except Exception:
        pass
    with _LOCK:
        try:
            _request("/system_stats", timeout=2)
            return
        except Exception:
            pass
        comfy = Path(root) / "tools" / "ComfyUI"
        python = comfy / ".venv" / "Scripts" / "python.exe"
        if not python.is_file():
            raise RuntimeError("ComfyUI ещё не установлен")
        _PROCESS = subprocess.Popen(
            [str(python), str(comfy / "main.py"), "--listen", "127.0.0.1",
             "--port", "8188", "--disable-auto-launch"],
            cwd=str(comfy), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    for _ in range(90):
        try:
            _request("/system_stats", timeout=2)
            return
        except Exception:
            time.sleep(2)
    raise RuntimeError("ComfyUI не запустился за 3 минуты")



def _unload_ollama_models():
    """Release chat-model VRAM before ComfyUI starts; fail closed on uncertainty."""
    try:
        running = json.loads(_request_ollama("/api/ps", timeout=5)).get("models", [])
    except Exception as exc:
        raise RuntimeError("\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u043f\u0440\u043e\u0432\u0435\u0440\u0438\u0442\u044c \u0437\u0430\u043d\u044f\u0442\u043e\u0441\u0442\u044c VRAM \u0432 Ollama; \u0433\u0435\u043d\u0435\u0440\u0430\u0446\u0438\u044f \u0438\u0437\u043e\u0431\u0440\u0430\u0436\u0435\u043d\u0438\u044f \u043e\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d\u0430") from exc
    for model in running:
        name = model.get("name")
        if not name:
            continue
        try:
            _request_ollama("/api/generate", {
                "model": name, "prompt": "", "stream": False, "keep_alive": 0
            }, timeout=60)
        except Exception as exc:
            raise RuntimeError("\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u0432\u044b\u0433\u0440\u0443\u0437\u0438\u0442\u044c \u043c\u043e\u0434\u0435\u043b\u044c Ollama \u0438\u0437 VRAM: " + name) from exc

    deadline = time.monotonic() + 10
    while True:
        try:
            remaining = json.loads(_request_ollama("/api/ps", timeout=5)).get("models", [])
        except Exception as exc:
            raise RuntimeError("\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442\u044c \u043e\u0441\u0432\u043e\u0431\u043e\u0436\u0434\u0435\u043d\u0438\u0435 VRAM \u0432 Ollama") from exc
        if not remaining:
            return
        if time.monotonic() >= deadline:
            names = ", ".join(item.get("name", "unknown") for item in remaining)
            raise RuntimeError("\u041c\u043e\u0434\u0435\u043b\u0438 Ollama \u0432\u0441\u0451 \u0435\u0449\u0451 \u0437\u0430\u043d\u0438\u043c\u0430\u044e\u0442 VRAM; \u0437\u0430\u043f\u0443\u0441\u043a ComfyUI \u043e\u0442\u043c\u0435\u043d\u0451\u043d: " + names)
        time.sleep(0.25)


def _request_ollama(path, payload=None, timeout=60):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request("http://127.0.0.1:11434" + path, data=data,
                                    headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def generate_image(root, output_dir, prompt, negative="", width=512, height=512, steps=20,
                   reference=None, denoise=0.55):
    root = Path(root)
    comfy = root / "tools" / "ComfyUI"
    checkpoint_dir = comfy / "models" / "checkpoints"
    checkpoints = [path for path in (sorted(checkpoint_dir.glob("*.safetensors")) +
                   sorted(checkpoint_dir.glob("*.ckpt"))) if path.stat().st_size >= 500_000_000]
    if not checkpoints:
        raise RuntimeError("Не установлена локальная модель изображений в ComfyUI/models/checkpoints")
    checkpoint = checkpoints[0].name
    if not 0.2 <= denoise <= 0.85:
        raise ValueError("Сила изменения референса должна быть от 0.2 до 0.85")
    _unload_ollama_models()
    ensure_server(root)
    client_id = uuid.uuid4().hex
    input_path = None
    if reference:
        ref_bytes, extension = reference
        if extension not in (".png", ".jpg", ".jpeg", ".webp"):
            raise ValueError("Референс должен быть PNG, JPG или WEBP")
        input_dir = comfy / "input"
        input_dir.mkdir(parents=True, exist_ok=True)
        input_path = input_dir / ("eidrum_ref_" + uuid.uuid4().hex + extension)
        input_path.write_bytes(ref_bytes)
    latent = ["4", 0]
    workflow = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["1", 1]}},
        "4": {"class_type": "EmptyLatentImage", "inputs": {
            "width": width, "height": height, "batch_size": 1}},
        "5": {"class_type": "KSampler", "inputs": {
            "seed": int(time.time_ns() % (2**32)), "steps": steps, "cfg": 7.0,
            "sampler_name": "euler", "scheduler": "normal", "denoise": denoise if reference else 1.0,
            "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": latent}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"filename_prefix": "EIDRUM", "images": ["6", 0]}},
    }
    if reference:
        workflow["8"] = {"class_type": "LoadImage", "inputs": {"image": input_path.name}}
        workflow["9"] = {"class_type": "ImageScale", "inputs": {
            "image": ["8", 0], "upscale_method": "lanczos", "width": width,
            "height": height, "crop": "center"}}
        workflow["10"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["9", 0], "vae": ["1", 2]}}
        latent = ["10", 0]
        workflow["5"]["inputs"]["latent_image"] = latent
    try:
        queued = json.loads(_request("/prompt", {"prompt": workflow, "client_id": client_id}, timeout=30))
        prompt_id = queued.get("prompt_id")
        if not prompt_id:
            raise RuntimeError("ComfyUI не принял задачу: " + json.dumps(queued, ensure_ascii=False)[:1000])
        result = None
        for _ in range(600):
            time.sleep(1)
            history = json.loads(_request("/history/" + prompt_id, timeout=15))
            item = history.get(prompt_id)
            if item and item.get("outputs"):
                for node in item["outputs"].values():
                    images = node.get("images", [])
                    if images:
                        result = images[0]
                        break
                if result:
                    break
            if item and item.get("status", {}).get("status_str") == "error":
                raise RuntimeError("ComfyUI не смог создать изображение")
        if not result:
            raise RuntimeError("Истекло время ожидания генерации изображения")
        query = urllib.parse.urlencode({"filename": result["filename"],
                                        "subfolder": result.get("subfolder", ""),
                                        "type": result.get("type", "output")})
        image_data = _request("/view?" + query, timeout=60)
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        name = uuid.uuid4().hex + ".png"
        (output_dir / name).write_bytes(image_data)
        return {"filename": name, "data": base64.b64encode(image_data).decode("ascii"),
                "width": width, "height": height, "model": checkpoint,
                "used_reference": bool(reference), "denoise": denoise if reference else 1.0}
    finally:
        if input_path:
            input_path.unlink(missing_ok=True)
