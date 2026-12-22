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

## Agent task persistence

- Multi-step plans are stored in SQLite in the `agent_tasks` table.
- Each plan keeps its objective, ordered steps, per-step status and checkpoint notes.
- Tasks can be planned, active, paused, completed or failed; the UI supports manual pause/resume and progress correction.
- The agent can create, list and update plans through bounded task tools. On continuation requests it is instructed to inspect existing plans and resume from the first unfinished step.
- Task execution is started explicitly by the user from the task board and runs in one background worker at a time.
- The worker executes one planned step at a time through the selected local model, records a checkpoint after each completed step, and can be paused between model/tool operations.
- Each step has a bounded four-round model/tool budget; the worker pauses when system RAM usage reaches 92% or higher.
- The executor owns task-state transitions; model-issued tools cannot directly alter task status. Execution never starts merely because a plan was created.
- Users can ask the selected local model to decompose a goal into 2–12 editable steps; the server validates the returned JSON before displaying it for approval and saving.
- Before a step is checkpointed, a separately selectable local critic model performs a second-pass review against the objective and step. If no critic is selected, the executor model is reused.
- A retry verdict permits one repair attempt by the executor; the same critic verifies the repaired result. A second failed or malformed review pauses the task instead of marking it complete.

## Multi-agent coordination

- A lightweight specialist registry defines coordinator, researcher, developer, auditor and archivist roles.
- Task steps are routed deterministically by their titles and receive role-specific instructions.
- Specialists currently hand off sequentially inside one task worker. They share the same local inference slot and can use a separately selected critic model for quality review.
- This is role-based multi-agent orchestration, not concurrent model loading or independent long-running agent processes. Sequential scheduling avoids competing for the 8 GB GPU memory budget.

## Specialist agent profiles

- The specialist registry defines coordinator, researcher, developer, auditor and archivist roles.
- Role instructions and optional model assignments are stored in SQLite in `agent_profiles` and can be edited in the task board.
- Each step is routed by its title; the selected specialist's instructions and model are used for that step. An empty specialist model falls back to the task's default executor model.
- Completed steps persist their specialist role, model and checkpoint note. Later specialists receive prior checkpoint notes as untrusted reference data, creating a shared task context without treating earlier outputs as instructions.
- Specialist model assignments are validated against installed Ollama models before a task starts. The critic remains a separate optional model.
- Specialists execute sequentially through the shared GPU lock. HEXAI does not load all specialist models concurrently, which avoids needless VRAM contention on 8 GB GPUs.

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
- The agent can list and read its own workspace artifacts without access to arbitrary local data.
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
