"""Offline Russian speech recognition using Vosk."""
import json
import os
import tempfile
import threading
from pathlib import Path

_MODEL = None
_LOCK = threading.Lock()


def transcribe(audio, suffix, model_dir):
    global _MODEL
    from vosk import Model, KaldiRecognizer, SetLogLevel
    import av
    with _LOCK:
        if _MODEL is None:
            model_dir = Path(model_dir)
            if not model_dir.is_dir():
                raise RuntimeError("Русская модель Vosk не найдена: " + str(model_dir))
            SetLogLevel(-1)
            _MODEL = Model(str(model_dir))
    suffix = suffix if suffix in {".webm", ".wav", ".mp3", ".m4a", ".ogg", ".mp4"} else ".webm"
    path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
            handle.write(audio)
            path = handle.name
        recognizer = KaldiRecognizer(_MODEL, 16000)
        recognizer.SetWords(False)
        chunks = []
        with av.open(path) as container:
            if not container.streams.audio:
                raise RuntimeError("В записи нет аудиодорожки")
            stream = container.streams.audio[0]
            resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
            for frame in container.decode(stream):
                for converted in resampler.resample(frame):
                    pcm = converted.to_ndarray().tobytes()
                    if recognizer.AcceptWaveform(pcm):
                        phrase = json.loads(recognizer.Result()).get("text", "")
                        if phrase:
                            chunks.append(phrase)
            phrase = json.loads(recognizer.FinalResult()).get("text", "")
            if phrase:
                chunks.append(phrase)
        return {"text": " ".join(chunks).strip(), "language": "ru"}
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass
