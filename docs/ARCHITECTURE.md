# HEXAI architecture

## Runtime

- Python 3.12 desktop entrypoint: `hxai/__main__.py`
- Loopback-only HTTP server: `hxai/server.py`
- Local Ollama adapter: `hxai/provider.py`
- SQLite persistence: `hxai/storage.py`
- Sandboxed agent tools: `hxai/agent_tools.py`
- Offline Russian speech recognition: `hxai/voice.py`
- ComfyUI image generation: `hxai/image.py`
- Browser UI: `hxai/web/`

## Request flow

1. The desktop entrypoint creates a random session token and binds the HTTP server to 127.0.0.1.
2. Browser requests use the loopback Host, same-origin check and session token.
3. Chat history, attachments, memory and persona profiles are stored locally.
4. Ollama provides streamed responses. Agent mode optionally sends a fixed tool schema.
5. The server validates every tool name and argument before execution.
6. Tool output is returned to the model and shown in the UI.
7. The agent loop is capped at three tool rounds per user turn.

## Agent sandbox

The tool set is read-only except for one narrowly scoped create-only workspace operation:

- system status and process list
- search within source/documentation files in the repository
- read a bounded text file inside the repository
- arithmetic evaluated through a restricted AST interpreter
- create-only Markdown, text, JSON and CSV artifacts in an isolated `data/agent_workspace` directory

Excluded paths include Git metadata, virtual environments, dependency trees, local data, ComfyUI, hidden directories, backups and credential-like files. Path resolution is checked against the repository root. No model-generated shell execution, source-tree writes, overwrites or deletions are available. The sole write tool creates new files in the isolated agent workspace.

## Persistence and recovery

- SQLite uses WAL and foreign keys.
- ZIP backups include the database, attachments, generated images and agent workspace artifacts.
- Automatic backups run daily while the desktop app is open and retain the latest seven copies.
- Authenticated endpoints list and download automatic and pre-restore ZIP snapshots.
- The local tools dialog lists and downloads workspace artifacts through authenticated endpoints.
- Restore validates archive paths, file count, expansion size, compression ratio and database integrity.
- Older database schemas are migrated during restore.
- A pre-restore snapshot is written before data replacement.
- Restore uses staged swaps and rollback on failure.

## GPU coordination

Ollama and ComfyUI share the GPU. The server serializes inference through a GPU lock and asks ComfyUI to release cached memory before chat generation.

## Test suites

- `tests/`: API, persistence, security boundaries, agent tools and backup recovery.
- `benchmark/`: offline benchmark harness smoke tests.
- `node --check hxai/web/app.js`: browser JavaScript syntax check.
- `.github/workflows/ci.yml`: runs compilation, JavaScript syntax validation, application tests and benchmark smoke tests on pushes and pull requests.
