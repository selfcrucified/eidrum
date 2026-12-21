"""Offline speech-to-text using faster-whisper."""
import os
import tempfile
import threading
from pathlib import Path

_MODEL = None
_LOCK = threading.Lock()


def transcribe(audio, suffix, model_dir):
    global _MODEL
    from faster_whisper import WhisperModel
    with _LOCK:
        if _MODEL is None:
            Path(model_dir).mkdir(parents=True, exist_ok=True)
            _MODEL = WhisperModel("small", device="cpu", compute_type="int8",
                                  download_root=str(model_dir))
    suffix = suffix if suffix in {".webm", ".wav", ".mp3", ".m4a", ".ogg", ".mp4"} else ".webm"
    path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
            handle.write(audio)
            path = handle.name
        segments, info = _MODEL.transcribe(path, beam_size=3, vad_filter=True)
        text = " ".join(segment.text.strip() for segment in segments).strip()
        return {"text": text, "language": info.language,
                "duration": round(info.duration, 2)}
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass
