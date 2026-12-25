"""Cooperative foreground priority for optional, resumable memory maintenance."""
import time
import threading

MIB = 1024 * 1024


def read_memory():
    try:
        import psutil
        return psutil.virtual_memory()
    except Exception:
        return None


def memory_pressure(percent=92, available_mib=1536):
    memory = read_memory()
    return bool(memory is not None and
                (memory.percent >= percent or memory.available < available_mib * MIB))


class BackgroundDeferred(Exception):
    """Retry later; never mark unfinished work as processed."""


class IdlePolicy:
    def __init__(self, active, agent_busy=lambda: False, *, quiet_seconds=5,
                 clock=time.monotonic, pressure=lambda: memory_pressure(85, 2048)):
        self.active = active
        self.agent_busy = agent_busy
        self.quiet_seconds = quiet_seconds
        self.clock = clock
        self.pressure = pressure
        self.last_foreground = clock()
        self._pressure_lock = threading.Lock()
        self._pressure_at = float("-inf")
        self._pressure_value = False

    def note_foreground(self):
        self.last_foreground = self.clock()

    def ready(self):
        return (not self.active and not self.agent_busy() and
                self.clock() - self.last_foreground >= self.quiet_seconds and
                not self._under_pressure())

    def _under_pressure(self):
        # Avoid a system-wide RAM query for every generated token.
        with self._pressure_lock:
            now = self.clock()
            if now - self._pressure_at >= 0.5:
                self._pressure_value = self.pressure()
                self._pressure_at = now
            return self._pressure_value

    def check(self):
        if not self.ready():
            raise BackgroundDeferred("Приоритет диалога или нехватка RAM")

    def stream(self, provider, model, messages, *, budget, stopped=lambda: False):
        """Close a partial generation at the next chunk; keep the cursor intact."""
        def check():
            if stopped():
                raise BackgroundDeferred("Фоновая обработка остановлена")
            self.check()

        check()
        # Prefer the source chat's model; never evict a different warm chat
        # model for optional maintenance. CPU embeddings are not chat models.
        resident = provider.loaded_models()
        if resident is None:
            raise BackgroundDeferred("Неизвестны загруженные модели")
        embeddings = set(provider.embedding_models()) if resident else set()
        if set(resident) - embeddings and model not in resident:
            raise BackgroundDeferred("Другая модель используется для диалога")
        check()
        stream = provider.stream_background(model, messages, budget)
        try:
            for chunk in stream:
                check()
                if chunk.get("done_reason") == "length":
                    raise BackgroundDeferred("Фоновая генерация достигла лимита")
                yield chunk
                if chunk.get("done"):
                    return
            raise BackgroundDeferred("Фоновая генерация не завершена")
        finally:
            close = getattr(stream, "close", None)
            if close:
                close()
