"""Model provider interface and local Ollama adapter."""
import json
from urllib.request import Request, build_opener, ProxyHandler

class ModelProvider:
    def models(self):
        raise NotImplementedError
    def stream(self, model, messages):
        raise NotImplementedError

class OllamaProvider(ModelProvider):
    # Explicitly bypass proxy settings for loopback traffic.
    BASE = "http://127.0.0.1:11434"
    def __init__(self):
        self.opener = build_opener(ProxyHandler({}))
    def _open(self, path, payload=None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(self.BASE + path, data=data, headers={"Content-Type": "application/json"})
        return self.opener.open(request, timeout=300)
    def models(self):
        with self._open("/api/tags") as response:
            return [item["name"] for item in json.load(response).get("models", [])
                    if item.get("name") and self.local_candidate(item)]
    @staticmethod
    def local_candidate(item):
        name=item.get("name","").lower()
        return not (name.endswith(":cloud") or "-cloud" in name or item.get("remote_model") or item.get("remote_host"))
    def stream(self, model, messages, tools=None):
        payload = {"model": model, "messages": messages, "stream": True, "think": False}
        if tools:
            payload["tools"] = tools
        with self._open("/api/chat", payload) as response:
            for line in response:
                chunk = json.loads(line.decode("utf-8"))
                if chunk.get("error"):
                    raise RuntimeError(chunk["error"])
                yield chunk
                if chunk.get("done"):
                    return
            raise RuntimeError("Ollama завершил поток без финального сообщения")
