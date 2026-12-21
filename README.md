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

4. Download one or more local models with Ollama, for example `ollama pull dolphin3:8b`.
5. Launch `start.cmd`. HEXAI opens in a native WebView2 window; if that fails, it falls back to the browser.

The launcher stores chat history under the repository's `data/` folder. Ollama models can be stored elsewhere by setting `OLLAMA_MODELS` before starting Ollama. The application server binds only to `127.0.0.1`.

## Local-only mode

To disable Ollama cloud features, set `OLLAMA_NO_CLOUD=1` or put `{"disable_ollama_cloud": true}` in `%USERPROFILE%\.ollama\server.json`, then restart Ollama. Keep the model tags local; HEXAI currently uses only the local Ollama API and does not implement cloud providers.

## Features

- Local Ollama adapter with streaming responses.
- Model selection and per-chat system persona.
- SQLite chat history.
- Black Ice interface.
- Model benchmark in `benchmark/` (11 prompts, JSON/CSV/Markdown reports).
- No automatic execution of shell commands.

## Current limitations

Markdown rendering, code highlighting, chat search/export, editable long-term memory, image generation and controlled app integrations are not yet implemented. Real model quality and GPU performance depend on the selected model, quantization and context length.

## Run tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m unittest discover -s benchmark -p "test_*.py" -v
```
