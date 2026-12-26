"""Model provider interface and local Ollama adapter."""
import json
import os
from urllib.request import Request, build_opener, ProxyHandler

class ModelProvider:
    def models(self):
        raise NotImplementedError
    def stream(self, model, messages):
        raise NotImplementedError
    def stream_background(self, model, messages, budget):
        return self.stream(model, messages)
    def stream_factual(self, model, messages):
        return self.stream(model, messages)
    def stream_structured(self, model, messages, schema):
        # Legacy local provider: the application still validates the result.
        return self.stream(model, messages)
    def supports_thinking(self, model):
        return None
    def stream_thinking(self, model, messages, budget):
        raise NotImplementedError
    def embedding_models(self):
        return []
    def loaded_models(self):
        """None means residency is unknown, not that no model is loaded."""
        return None
    def model_digests(self):
        """Exact installed local chat tags and their immutable identities."""
        return {}
    def embedding_identity(self, model):
        raise NotImplementedError
    def embed(self, model, texts):
        raise NotImplementedError

class OllamaProvider(ModelProvider):
    # Explicitly bypass proxy settings for loopback traffic.
    BASE = "http://127.0.0.1:11434"
    def __init__(self, keep_alive=None):
        self.opener = build_opener(ProxyHandler({}))
        # Keep the active chat model resident briefly to avoid repeated cold loads.
        # Set EIDRUM_OLLAMA_KEEP_ALIVE=0 to restore Ollama's immediate-unload behavior.
        self.keep_alive = str(keep_alive if keep_alive is not None else
                              os.environ.get("EIDRUM_OLLAMA_KEEP_ALIVE", "10m")).strip() or "10m"
    def _open(self, path, payload=None, timeout=300):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(self.BASE + path, data=data, headers={"Content-Type": "application/json"})
        return self.opener.open(request, timeout=timeout)
    def _local_tags(self, timeout=5):
        with self._open("/api/tags", timeout=timeout) as response:
            return [item for item in json.load(response).get("models", [])
                    if item.get("name") and self.local_candidate(item)]
    @staticmethod
    def embedding_candidate(item):
        name = item.get("name", "").lower()
        family = (item.get("details") or {}).get("family", "").lower()
        return (any(word in name for word in ("embed", "bge-", "gte-", "minilm", "e5-"))
                or family in {"bert", "nomic-bert", "embeddinggemma", "bge"})
    def models(self):
        return [item["name"] for item in self._local_tags() if not self.embedding_candidate(item)]
    def model_digests(self):
        return {item["name"]: item.get("digest") for item in self._local_tags()
                if not self.embedding_candidate(item)}
    def loaded_models(self):
        try:
            with self._open("/api/ps", timeout=3) as response:
                entries = json.load(response)["models"]
            if not isinstance(entries, list):
                return None
            names = set()
            for item in entries:
                name = item.get("name") or item.get("model")
                if not isinstance(name, str) or not name:
                    return None
                names.add(name)
            return names
        except Exception:
            return None
    def embedding_models(self):
        return [item["name"] for item in self._local_tags() if self.embedding_candidate(item)]
    def embedding_identity(self, model):
        for item in self._local_tags():
            if item["name"] == model and self.embedding_candidate(item):
                return item.get("digest")
        raise ValueError("Локальная модель эмбеддингов не найдена")
    def embed(self, model, texts):
        # The model is selected from local /api/tags only. Avoid consuming VRAM
        # needed for conversational inference; release the small CPU model sooner.
        self.embedding_identity(model)
        payload = {"model": model, "input": texts, "keep_alive": "30s", "truncate": False,
                   "options": {"num_gpu": 0, "num_thread": 2}}
        with self._open("/api/embed", payload, timeout=12) as response:
            result = json.load(response)
            if result.get("error"):
                raise RuntimeError("Ошибка локальных эмбеддингов")
            return result["embeddings"]
    @staticmethod
    def local_candidate(item):
        name=item.get("name","").lower()
        return not (name.endswith(":cloud") or "-cloud" in name or item.get("remote_model") or item.get("remote_host"))
    def supports_thinking(self, model):
        try:
            with self._open("/api/show", {"model": model}, timeout=5) as response:
                metadata = json.load(response)
            # Newer Ollama exposes exact per-model controls. This policy
            # implements only boolean on/off; named levels are not guessed.
            if "thinking" in metadata:
                controls = metadata["thinking"]
                values = controls.get("values") if isinstance(controls, dict) else None
                if not isinstance(values, list) or not all(type(v) in (str, bool) for v in values):
                    return None
                return any(v is True for v in values) and any(v is False for v in values)
            # Compatibility with older local releases that advertise the
            # capability but do not expose the newer controls object.
            caps = metadata.get("capabilities")
            if not isinstance(caps, list) or not all(isinstance(cap, str) for cap in caps):
                return None
            return "thinking" in caps
        except Exception:
            return None
    def stream_thinking(self, model, messages, budget):
        if type(budget) is not int or not 1 <= budget <= 2048:
            raise ValueError("Некорректный лимит мышления")
        return self._chat_stream({"model": model, "messages": messages, "stream": True,
                                  "think": True, "keep_alive": self.keep_alive,
                                  "options": {"num_predict": budget, "temperature": 0}})
    def stream_background(self, model, messages, budget):
        # Optional maintenance is finite and does not pin the chat weights for
        # the ordinary ten-minute interactive keep-alive period.
        if type(budget) is not int or not 1 <= budget <= 2048:
            raise ValueError("Invalid background output budget")
        return self._chat_stream({"model": model, "messages": messages, "stream": True,
                                  "think": False, "keep_alive": "60s",
                                  "options": {"num_predict": budget, "temperature": 0}})
    def stream_factual(self, model, messages):
        # Only focused factual/correction turns use a lower-variance decode.
        # Ordinary chat and creative/persona interactions keep model defaults.
        options = {"temperature": 0, "num_predict": 384}
        # Paired live calibration: this exact Qwen tag loops at temperature
        # zero. The same penalty hurt Dolphin, so do not generalize by family.
        if model == "huihui_ai/qwen3-abliterated:8b":
            options.update(repeat_penalty=1.18, repeat_last_n=128)
        return self._chat_stream({"model": model, "messages": messages, "stream": True,
                                  "think": False, "keep_alive": self.keep_alive,
                                  "options": options})
    def stream_structured(self, model, messages, schema):
        # Constrain only this dedicated planning pass; ordinary chat options
        # and tool calling remain unchanged.
        return self.stream(model, messages, response_schema=schema)
    def stream(self, model, messages, tools=None, response_schema=None):
        payload = {"model": model, "messages": messages, "stream": True, "think": False,
                   "keep_alive": self.keep_alive}
        if tools:
            payload["tools"] = tools
        if response_schema is not None:
            payload["format"] = response_schema
            payload["options"] = {"temperature": 0, "num_predict": 512}
        return self._chat_stream(payload)
    def _chat_stream(self, payload):
        with self._open("/api/chat", payload) as response:
            for line in response:
                chunk = json.loads(line.decode("utf-8"))
                if chunk.get("error"):
                    raise RuntimeError(chunk["error"])
                yield chunk
                if chunk.get("done"):
                    return
            raise RuntimeError("Ollama завершил поток без финального сообщения")
