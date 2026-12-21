# HEXAI

Local-first, model-agnostic AI platform by HEX Bureau.

## Windows quick start

1. Install Python 3.12 and Ollama.
2. Clone this repository.
3. In PowerShell, from the repository folder:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-desktop.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m unittest discover -s benchmark -p "test_*.py" -v
```

4. Download local models with Ollama, for example `ollama pull dolphin3:8b`, `ollama pull huihui_ai/qwen3-abliterated:8b`, and `ollama pull qwen2.5vl:3b`.
5. Launch `start.cmd`.

Chat history, memories, attachments and generated images are stored locally under `data/`. Ollama model storage is configured separately. The application binds only to `127.0.0.1`.

## Local privacy

- Ollama cloud features are disabled in the local server configuration.
- No cloud model providers are configured.
- The application server binds to loopback only.
- Uploaded files and conversations remain in the local data directory.
- Chat history search and saved memory are local SQLite operations.
- No shell commands are executed from model output.

## Features

- Local Ollama adapter with streaming responses and model selection.
- SQLite chat history and authenticated loopback API.
- Per-chat system persona.
- Editable long-term memory, shared across chats; explicit `Запомни:` messages can save facts.
- Safe Markdown rendering, inline formatting, lists, links and syntax-coloured code blocks.
- Code copy controls.
- Search through chat titles and message content.
- Local attachments: PNG, JPEG, WEBP, GIF, TXT, Markdown, CSV, JSON, source files, PDF and DOCX.
- Image attachments are passed to vision-capable Ollama models such as Qwen2.5-VL.
- PDF text extraction via pypdf; DOCX text extraction via the standard library.
- Offline Russian speech-to-text via Vosk small model.
- Local system speech playback through Windows/WebView speech synthesis.
- ComfyUI local image generation with the installed `DreamShaper8_pruned.safetensors` checkpoint (512–768 px, 5–30 steps).
- Black Ice interface.

## Local model setup

Ollama models can be stored outside the repository by setting `OLLAMA_MODELS`. Keep `OLLAMA_NO_CLOUD=1` enabled or set `{"disable_ollama_cloud": true}` in `%USERPROFILE%\.ollama\server.json`.

For Russian dictation, the Vosk model is stored under `voice_models/vosk/`. On Windows, if the project path contains non-ASCII characters, configure `HEXAI_VOSK_MODEL` to an ASCII path to the model. The bundled launcher uses `K:\HEXAI_VOICE\vosk-model-small-ru-0.22`.

For image generation, ComfyUI runs locally on `127.0.0.1:8188`. The installed checkpoint is `DreamShaper8_pruned.safetensors` in `models/checkpoints`. The local checkpoint is kept outside Git because of its size. ComfyUI uses the RTX 3060 Ti CUDA runtime; Ollama and ComfyUI inference are serialized to avoid competing for 8 GB of VRAM.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m unittest discover -s benchmark -p "test_*.py" -v
node --check hxai/web/app.js
```

## Current limitations

- Automatic memory extraction is explicit-command based; HEXAI does not silently store arbitrary conversation details.
- Image generation requires a separately downloaded checkpoint; ComfyUI runtime is installed but no checkpoint is bundled.
- The current Vosk Russian model is compact and may be less accurate than larger speech models.
- Voice playback uses local system voices available to WebView.
- PDF text extraction does not perform OCR on scanned pages.
- DOCX extraction reads document text, not complex layout, comments or embedded objects.
- No cloud services or remote inference providers are implemented.
