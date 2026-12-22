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
- The executor owns task-state transitions; model-issued tools cannot directly alter task status. Execution never starts merely because a plan was created. While the worker runs, the server rejects external edits/deletion of its task (including from chat tools) and backup restore. The runner enforces its own tool allowlist at dispatch, not only in the model schema. Pause requests are checked after model and critic inference before checkpointing.
- Users can ask the selected local model to decompose a goal into 2–12 editable steps; the server validates the returned JSON before displaying it for approval and saving.
- Before a step is checkpointed, a separately selectable local critic model performs a second-pass review against the objective and step. If no critic is selected, the executor model is reused.
- A retry verdict permits one repair attempt by the executor; the same critic verifies the repaired result. A second failed or malformed review pauses the task instead of marking it complete.

## Agent execution journal and recovery

- Each explicit run has a unique ID. SQLite stores its start, step starts, tool calls before execution and corresponding tool results, specialist answers, critic verdicts, confirmed checkpoints, pauses and failures. Call IDs correlate attempts and results; an unmatched call does not prove execution.
- Checkpoints and their completion events are written in one transaction. Tool data previews are size-bounded; the critic receives recent actual tool results in addition to the model's answer. The review remains model-assisted, not a guarantee of correctness.
- The authenticated task journal API provides newest-first pagination (up to 200 events per request). The task board shows a collapsible journal, including timestamps, specialist/model, stage and result. Events are local, included in backups and removed with their task.
- Starting HEXAI or restoring a backup detects abandoned active runs. Unconfirmed stages return to pending and the task is paused; completed stages stay intact. Provider failures also pause the task rather than discarding progress. Resume always requires a user action; the resumed specialist receives recent prior tool records to avoid blindly duplicating work.
- Model-issued actions remain bounded to four tool rounds with at most eight calls in a round per attempt. Automatic and manual backup creation wait until the runner is stopped to avoid mismatching database and workspace snapshots.


## Multi-agent coordination

- A lightweight specialist registry defines coordinator, researcher, developer, auditor and archivist roles.
- Task steps are routed deterministically by their titles and receive role-specific instructions.
- Specialists currently hand off sequentially inside one task worker. They share the same local inference slot and can use a separately selected critic model for quality review.
- This is role-based multi-agent orchestration, not concurrent model loading or independent long-running agent processes. Sequential scheduling avoids competing for the 8 GB GPU memory budget.

## Specialist agent profiles

- The specialist registry defines coordinator, researcher, developer, auditor and archivist roles.
- Role instructions and optional model assignments are stored in SQLite in `agent_profiles` and can be edited in the task board.
- Each step is automatically routed by its title, with a visible preview and an optional explicit user-selected role. The assignment is persisted in the task and can be changed on unfinished steps while the runner is stopped. Older plans without assignments remain automatic. Reopening a completed step clears its old execution identity and checkpoint.
- The selected specialist's instructions and model are used for that step. An empty specialist model falls back to the task's default executor model. The actual role and model appear on completed steps.
- Completed steps persist their specialist role, model and checkpoint note. Later specialists receive prior checkpoint notes as untrusted reference data, creating a shared task context without treating earlier outputs as instructions.
- Specialist model assignments needed for unfinished steps are validated against installed Ollama models before a task starts. The critic remains a separate optional model.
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

## Planned conversational characters (after the agent milestone)

Conversational characters are separate from the five task specialists. The existing
`persona_profiles` and per-chat persona prompts are a storage foundation, not the
finished NPC experience.

- Create and manage multiple reusable character profiles with individual names,
  optional avatars, backstories, speech styles, instructions and example dialogue.
- Select a saved character when starting a normal chat; show the selected identity
  in the conversation header and assistant messages. Keep a default HEXAI assistant.
- Persist the character identity and configuration with the chat. Editing/deleting
  a profile must not silently change existing conversations; switching is explicit.
- Offer an optional local model and generation settings per character; use the
  chosen chat model when unset. No need to load multiple models for one normal chat.
- Keep ordinary characters independent from specialist role routing, tools and
  background task execution. A character profile does not grant tool permissions.
- Character-specific memories and voices are follow-up options; shared memory should
  be an explicit, understandable setting. All character data remains local and
  migrates safely through existing backup/restore.
