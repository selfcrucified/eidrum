# EIDRUM architecture

## Runtime

- Python 3.12 desktop entrypoint: `eidrum/__main__.py`
- Loopback-only HTTP server: `eidrum/server.py`
- Local Ollama adapter: `eidrum/provider.py`
- SQLite persistence: `eidrum/storage.py`
- Sandboxed agent tools: `eidrum/agent_tools.py`
- Offline Russian speech recognition: `eidrum/voice.py`
- ComfyUI image generation: `eidrum/image.py`
- Browser UI: `eidrum/web/`

## Request flow

1. The desktop entrypoint creates a random session token and binds the HTTP server to 127.0.0.1.
2. Browser requests use the loopback Host, same-origin check and session token.
3. Chat history, attachments, memory and persona profiles are stored locally.
4. Ollama provides streamed responses. Agent mode optionally sends a fixed tool schema.
5. The server validates every tool name and argument before execution.
6. Tool output is returned to the model and shown in the UI.
7. The agent loop is capped at three tool rounds per user turn.

## Evidence attribution

`eidrum/grounding.py` builds an ephemeral, typed source ledger from the actual
scope-filtered excerpts selected for inference, not from model-generated
citations or a fresh unrestricted search. Current user input, saved records,
historical/retired versions, archival user/assistant excerpts, document excerpts,
tentative associative matches, task-state snippets and successful/failed tool
results retain distinct provenance types. At most 18 static and 28 total entries
are labeled, leaving slots for tools. Source markers are inserted using ephemeral
placeholders after escaping citation lookalikes in the underlying text. No
additional model or independent external verification is performed.

Grounded turns expose short source markers in context and native tool references
in a small system manifest; native tool content remains JSON. The bounded
streaming citation filter retains only incomplete marker suffixes, validates
references against identifiers actually rendered/delivered to the model, not merely registered in the turn ledger, and substitutes a visible marker for invented or undelivered references. Exact URL provenance uses only delivered or server-used fragments. After generation a CPU-only audit compares external URLs
with tagged input fragments and checks a deliberately narrow set of affirmative first-person, omitted-subject
and passive test/Git completion claims against current successful tool events.
An unsupported execution claim also receives a server-authored correction note
in the answer, so copying the text retains the warning.
`eidrum/claim_audit.py` additionally checks a narrow set of cited literals
after completed non-deterministic generation: explicit dates (ISO or DMY),
version identifiers, explicitly labeled letter-digit identifiers, marked direct quotes, and RAM/CPU percentages citing
one current successful system-status result. The latter uses the exact
structured field with display-precision rounding, never a different metric.
Only citations in the same sentence and actually delivered excerpts are
considered. The audit skips code, hedged examples and ambiguous metrics.
It uses at most 12,000 characters per ephemeral source, 24,000 answer
characters and 24 comparisons; truncated unmatched excerpts are inconclusive.
It adds an audit warning and copy-safe notice for observed mismatches, and
records weak-only archival/historical provenance separately and labels answers relying entirely on such sources as unverified, not false. Exact literal
presence is not entailment, independent fact-checking, or a confidence score.
Mentions in quotes/code and general factual claims are not treated as verified.
A valid marker establishes source availability only, never semantic entailment,
truth or confidence. Failed/incomplete/uncited responses remain visibly distinct.

The final `grounding_result` stores status, separate delivered and locally used counts (the legacy available count remains registered entries), used references with compact previews,
invalid markers, unmatched action/URL warnings, bounded literal audit results
and a bounded execution list (not full source text);
original archive records remain intact. Migration runs on startup and backup
restore. Current tool result persistence uses valid bounded JSON, including
explicitly marked previews for oversized outputs. Grounding is opt-out via the
composer and API. Ordinary no-evidence chat retains the existing streaming
protocol unless an explicit unsupported action claim is detected.

## Explicit current-source extraction

When a user explicitly asks for a literal field value only from the provided
data/text below, `source_lookup.py` recognizes a bounded, delimited current
message. Example:

```text
Ответь только по данным ниже. Верни только значение поля или «Неизвестно».
Данные:
Название: Устройство
Код гарантии: QY-43
Вопрос: Какой код гарантии?
```

With a full key/value record, exact field names (case and whitespace
normalized) return the actual value on CPU, or `Неизвестно` for missing,
unspecified or contradictory values. Duplicate identical values are fine;
different fields/values are not guessed. For prose, use `Текст:` and
`Верни дословное значение или «Неизвестно».`; one schema-constrained model
pass receives only a JSON source and question, no archive/persona/tool
schema. Reject malformed, duplicate-key, truncated or unbacked spans;
short explicitly named identifier questions additionally require one unique
literal identifier adjacent to the requested label, not a different field;
indirect or ambiguous identifiers are conservatively unresolved.
A found value must occur verbatim inside a supporting span that itself
occurs in the source, not a substring of another identifier. A narrow
model-directed override-sentence guard rejects directive text as factual
support. This does not prove semantic relevance, external truth or general
prompt-injection resistance. Results record found/missing/conflict/unverified
status, model attempts and original user message provenance; no model-proposed
citation or memory suggestion is issued. The source cap is 8,000 characters:
no silent truncation. Ordinary chat, manual, agent, project and attachment
paths are not replaced. Explicit self-review/native thinking is skipped for
this dedicated closed/one-pass route.

## Adaptive turn routing

`eidrum/routing.py` selects a deterministic plan from the current user text
and explicit API flags, before any retrieval. The optional send parameter
`route: "auto" | "manual"` defaults to auto. The existing `agent: true`
overrides the router. Explicit memory intent (including resume, chronology,
dated facts and document references) reallocates up to 1,200 characters from
recent context to archive recall while keeping the total budget unchanged.
Exact short social turns keep recent context and saved facts but skip archive
and embedding retrieval. Ambiguous turns preserve ordinary retrieval, and
attachment requests are never treated as trivial or given automatic tools.
Review settings remain authoritative; auto additionally recognizes narrow
complex reasoning requests. No classifier model or extra inference pass is
required for the routing decision.

Exact arithmetic, closed symbolic reasoning and narrowly matched unavailable live-source questions emit
a deterministic answer without acquiring the GPU slot. A calculation uses
the existing bounded arithmetic evaluator. Other explicit read requests can
run one deterministic preflight from a hard-coded allowlist: status, processes,
project search or a bounded project-file read. The full result is recorded in
the existing tool-event history; a bounded excerpt is supplied to the model
as untrusted data. A failed or forbidden preflight returns the actual error
without inference. The ordinary model receives no tool schema and its unsolicited
tool calls are rejected. Only the explicitly selected agent mode uses the
existing multi-round tool loop. The per-chat active guard still protects CPU
routes and backup operations. NDJSON route events expose nonordinary strategies
while ordinary-chat frames retain their previous structure. Route metadata
is stored with the assistant message; the schema
also migrates during backup restore. The router is deliberately conservative:
it does not infer general external data requirements or guarantee that the
model accurately paraphrases a tool result.

## Optional local model dispatch

The separate `model_routing.py` policy consumes the already selected turn
strategy, current user text, real image-attachment presence and installed
model tags. `model_policy: "fixed" | "auto"` defaults to fixed for existing
API clients. The authenticated `/api/model-routing` GET/PUT stores an opt-in
UI preference and four exact local model role assignments in SQLite.
Only explicitly assigned text specialists may be selected: fast social turns,
explicit coding requests, review/deep reasoning and experimental planning.
Manual and agent mode, text-model persona pins, retrieval and local read
routes retain the selected base. An image may select a configured recognized
vision model or the single installed recognized vision tag; ambiguous choices
require configuration. Vision capability is a name heuristic, not verified
model capability metadata.

Automatic dispatch changes only the inference tag for this turn. Chat
configuration, persona prompts and memory access remain unchanged. No new
inference pass, cloud request, model download or forced unload is added.
Fast-turn residency is read from the local Ollama process list under the
existing inference lock, and unavailable residency data keeps the base.
Missing text specialists fall back to the base; no deterministic no-inference
answer touches the model process list. Each auto-routed answer persists a
bounded selection trace in `routing_result`, including selected/base tag,
role and reason. Configuration and traces survive backup/restore. This is
conservative rule dispatch, not measured per-task model superiority or a
guarantee about Ollama VRAM residency. Real model/latency tests are separate.

Role calibration is a separate offline CLI, `eidrum.model_calibration`.
It compares exact installed text model artifacts on 16 fixed, synthetic
format/code/logic cases per model (thinking disabled, bounded decoding),
writes an incremental report, and stops if other models occupy Ollama.
The authenticated preview endpoint validates fixture identity, completeness,
finite metrics and installed tag/digest equality; it recomputes pass counts
from literal answer tokens rather than trusting imported scores. Fast roles
require 4/4; code and deep roles require at least 5/6. A unique quality leader
may be suggested; tied quality requires same-host latency, three warm
correct samples per leader and a material speed lead (15% and 100 ms).
Ambiguous or low scores produce no suggestion. Reports are advisory local
data, not attested performance records. Applying suggestions only fills the
editor; explicit saving/activation remains required. No runtime inference
or writing to chat memory occurs through the preview.

The JavaScript runtime smoke test executes the client bootstrap, configuration,
composer and selected-model trace against a simulated DOM and HTTP responses
to catch accidental source truncation; visual verification is separate.

## Adaptive native thinking

`thinking.py` is a turn-scoped policy after local model selection, independent
of the model routing settings. The chat API accepts `thinking: "off" | "auto" | "on"`
(API default off; composer default auto) and `thinking_depth: "auto" | "quick" | "standard" | "deep"`
(auto by default). Budgets are 512/1024/2048 total generation tokens. Only
eligible turns can use a manual depth; automatic depth considers the user's
instruction prefix: explicit brief-thinking request (512), strong deep or
long explicitly coding task (2048), otherwise 1024. Always mode defaults
to 2048. Output brevity alone does not reduce depth; pasted fenced source
does not determine depth through its text. No extra inference to classify
complexity and no speculative increase in budget after a failed pass.
The provider checks the selected model's exact local `/api/show` capabilities
only on eligible turns. Where `thinking.values` is available, both exact
boolean controls are required; older capability lists are supported as a
compatibility path. Model-defined string levels are not guessed (see the
[Ollama thinking controls documentation](https://docs.ollama.com/capabilities/thinking)).
Failures, unknown metadata and unsupported models remain on ordinary inference. Rules inspect only the actual user prompt:
standalone factual/correction focus, explicit deep analysis or complex coding action in auto; no additional
classifier pass. Native thinking is not invoked for symbolic/no-source/exact
recall answers, agents, planner/tool routes, attachments or vision.
Explicit self-review takes priority; native thinking replaces implicit review
rather than routinely doing both. Default legacy and structured/tool provider
requests still send `think: false`.

The native stream strips the separate thinking field, sends phase-only
progress updates, and records requested mode, reason, actual depth, depth-selection
reason, token budget, observed
thinking, attempts and completion/fallback status in the existing route trace.
A failed or empty native pass may be retried once as normal chat; partial output
or cancellation is never retried. The budget counts thinking and final answer,
so a truncated answer is visibly marked. No new memory schema, GPU concurrency,
model downloads or transcript archive. A separate paired calibration CLI scores
12 synthetic code/logic tasks at equal budget with both modes. Its optional
depth sweep rotates off/quick/standard/deep configurations over the same
12 tasks (48 probes). The existing authenticated report preview recognizes
a complete depth sweep, validates full fixture coverage/finite metrics,
recomputes strict answers and checks the installed model's exact digest.
A suggested depth must finish every probe for the role, show native
thinking, achieve at least 5/6 correct, and strictly improve on the valid
non-thinking baseline without losing any baseline-correct case.
Highest accuracy wins, then smallest tested ceiling, not claimed fastest
latency. No calibration profile is silently persisted or applied. Live
thinking quality/latency on the target PC is still unmeasured.

## Closed symbolic reasoning

Auto пересчитывает до 24 последовательных пользовательских уточнений или перепроверок в одном обычном чате. Основа — последняя поддерживаемая целиком задача; ответы модели не используются как условия. Явная замена и уточнение параметра используют точную рациональную арифметику. При совпадении нескольких чисел перечисляются их роли и значения; короткое уточнение («процент», «база», «правая часть») применяется только к незавершённой неоднозначной замене. История заново воспроизводит также результат уточнения, отмену ожидающей замены и нейтральные благодарности. Неизвестное значение или неподдерживаемая замена не меняет исходные условия; при превышении окна EIDRUM просит повторить актуальные условия вместо догадки. Закрытые логические задачи поддерживают перепроверку и замену целой цитируемой посылки (не вопроса или подстроки); новая задача должна проходить тот же локальный решатель. Чужая тема, вложения, проект, ручной режим и явно включённые источники по-прежнему ограничивают replay. Более широкое окно используется только закрытым парсером, не увеличивая контекст для модели. Трасса включает ID пользовательских сообщений, актуальное условие, изменения и ожидающие варианты; исходные чаты не изменяются. Неподдерживаемые формулировки идут обычным путём. Для обычных исправлений EIDRUM цитирует спорный ответ как непроверенные данные.

`eidrum/reasoning.py` is a bounded CPU solver invoked only by automatic
routing on the complete current user text (not on retrieved or generated
content). It recognizes narrow Russian task grammars and formal labels:
percentage arithmetic, exact discrete batch counts with returns, linear
equations, universal class relations, elementary implications, participant
ordering and a literal integer/list-expression subset of Python. Numeric
operations use `Fraction` with bounded input and output size. Class
inclusion uses transitive closure and disjointness. Partial orders use subset
dynamic programming (at most eight participants) and accept a rank only
if it is fixed across all complete valid orders. Inflected Russian names
are matched against explicitly named participants rather than guessed.
An AST interpreter supports a few integer operations, literal sequences,
indexing/slicing and four pure aggregation operations. No arbitrary Python
execution, calls, attributes, filesystem operations or model-provided tool
arguments are permitted.

The `reasoning` route carries the computed rule/result/steps
and emits an ordinary persisted `solve_symbolic` tool event with
deterministic evidence. This internal event is not a new exposed agent
tool or part of the generic automatic-tool allowlist. It completes before
the inference lock, does not call the model, and acknowledges skipped
optional model review. It can take precedence over a stray historical
keyword in a closed puzzle but not explicit recall, attachments or
manual/agent mode. An unsupported or unrecognized task returns to ordinary
routing. A recognized problem with inconsistent/undefined/underdetermined
data can report that directly without guessing. The resulting evidence
establishes how the calculation was derived under the stated assumptions,
not that the input describes the real world accurately.

## Model-assisted arithmetic formalization

`eidrum/formalization.py` extends the closed solver without teaching the model
new weights. The explicit experimental `plan` routing mode selects `formalize` only for narrowly
recognized quantitative intent with 2–12 unambiguous numeric occurrences in
a bounded current-user prompt; exact closed tasks take priority. It rejects
date/range/grouped-number ambiguity, code/quoted text, explicit retrieval
and attachment requests, and leaves explicit review, manual and agent modes
unchanged. Default Auto does not invoke model-assisted plans.

A single constrained Ollama generation uses a JSON schema and a dedicated system instruction and an
annotated current prompt, never persona instructions, archived chats,
documents, or a tool schema. The model emits strict JSON: either
`{"status":"unsupported","steps":[]}` or `{"status":"solve","steps":[{"op":"mul","args":["N1","N2"]}]}`.
The server re-extracts numeric source slots from the original question,
rejects duplicate JSON keys, unknown fields/operators, unknown or future
references, arbitrary literals, invalid arity, tool calls, excessive output
or incomplete streams. At most 12 operations are evaluated as bounded exact
fractions. Supported operations are basic arithmetic, sums/means/min/max,
relative percentage operations and sign/absolute value. All source
occurrences and all proposed steps must be dependencies of the last result.
The planner cannot run general tools or arbitrary code. It may decline when
unit conversion, missing facts, rounding or explanation is required.

Success emits one stored `calculate_plan` event (source spans, values,
operations and intermediate results) and a server-rendered numeric answer;
the `conditional_result` grounding status explicitly distinguishes checked
arithmetic from an unverified semantic interpretation. No extra response
generation or self-review pass is forced. Context assembled for potential
fallback is not sent to the planner, and unused recall references are not
stored as success evidence. Failure emits a controlled diagnostic event,
does not expose raw planner text, and falls back once to the normal chat
stream with `formalization_unverified` status. This route uses the ordinary
GPU lock for its one model pass; the arithmetic itself runs on CPU. The
plain-text fallback notice is omitted only for an explicitly numeric-only
format; UI status is still present. Scope and calculation validity are not
a proof of the user's intended equation or of real-world source facts.

## Chat self-review

`eidrum/review.py` implements a bounded review pipeline separate from the task
runner. The send API accepts `review: "off" | "auto" | "on"`; auto uses a narrow
explicit-review intent matcher plus complex-reasoning intent in automatic routing, leaving ordinary text streaming unchanged. The
pipeline holds the existing inference lock and uses the same local model for all
passes. NDJSON review phase events update the composer without exposing drafts.
The critic receives the exact text inference context as quoted data, with a strict
JSON verdict and bounded issues. Для аудитора Ollama запрашивается ограниченная JSON-схема с детерминированным декодированием, а повторяющиеся поля отклоняются локальным валидатором. Это не внешняя проверка истинности. Если текущая задача целиком распознаётся закрытым решателем и пользователь явно просит краткий формат, вычислитель проверяет черновик до вызова аудитора, исправляет ошибочный или неполный ответ и сохраняет метод symbolic; дополнительная генерация не нужна. Для неподдерживаемой задачи или ответа с пояснениями остаётся модельный аудитор. A repair is labeled successfully reviewed only
after a second pass. If that pass is uncertain or malformed, the repaired candidate
is retained with a visible uncertainty status rather than silently reverting to
the flagged draft. If repair generation itself fails, the original is kept with
a warning.
There are at most four generation passes, no tools, and no new model loaded.
Context, draft and critic output have character budgets; oversized or image-bearing
contexts skip review. These are conservative character limits, not token guarantees.
Only the selected assistant reply and compact review result are stored. The schema
migration also runs during backup restore. Review results describe model judgment,
not independent source verification.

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
- Starting EIDRUM or restoring a backup detects abandoned active runs. Unconfirmed stages return to pending and the task is paused; completed stages stay intact. Provider failures also pause the task rather than discarding progress. Resume always requires a user action; the resumed specialist receives recent prior tool records to avoid blindly duplicating work.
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
- Specialists execute sequentially through the shared GPU lock. EIDRUM does not load all specialist models concurrently, which avoids needless VRAM contention on 8 GB GPUs.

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
- `node --check eidrum/web/app.js`: browser JavaScript syntax check.
- `.github/workflows/ci.yml`: runs compilation, JavaScript syntax validation, application tests and benchmark smoke tests on pushes and pull requests.

## Dialogue focus

`dialogue.py` selects conservative lexical focus only for automatic ordinary
chat without project/attachment context. A standalone fact or joke bypasses
archive and recent example turns; explicit correction retains the bounded
original user requests and disputed reply in the system context as unverified
data. Short reactions keep only a small recent window. The full stored history
is unchanged. User and saved source text are not rewritten; the inference
view of assistant history removes leading echoed evidence metadata. Automatic
source markup does not promote weak history and persona text to authoritative
claims. Explicit recall, agents, projects and manual routes remain separate.
Task accuracy precedes the active persona, whose stored profile is preserved.
Focused ordinary factual/correction streams use temperature 0 and a bounded
384-token generation; native thinking retains its own depth budget. No extra
classifier model call, independent truth verification or model weight change.

The local-focus policy also recognizes a short confirmation after a specific
offer, an ambiguous selection, small follow-up and explicit joke continuation.
Confirmation normalization applies only to the inference message, never stored
user text. The offer's tail is retained under the bounded context budget.
Reactions and joke continuations quote nearby roles as unverified data rather
than model-role examples. An ambiguous confirmation is handled by a closed
clarification reply before acquiring the GPU slot; it never chooses a variant.
A later explicit ordinal or exact label can select from a terminal list of up
to five options, including across up to two persisted deterministic
clarifications. The selection trace identifies the original assistant row;
the cited options are inference data, not verified claims. A clear rejection
of a terminal offer also requires no inference. Short continuations use only
the current chat when a recent user/assistant pair exists. The bounded local
context reserves the original substantive user request, the answer anchor
and nearby short user turns; long text retains both ends and, when matched,
a relevant middle excerpt. A recent explicit courtesy exchange may be skipped.
The rules do not recognize arbitrary implicit intent and are disabled for
explicit grounding/review, manual, project and attachment routes.
Long revisions and special/context-sensitive routes stay on the original path.
Confirmed assent includes the exact bounded terminal offer in the inference
user message. A terminal direct output-format instruction is repeated only
from retained user rows, with the original user message ID in the route
trace; an explicit change of format or explanatory follow-up overrides it.
`execution.py` has a small streaming format normalizer (200 characters
maximum) for one-word punctuation and complete, unambiguous single
letter-digit identifiers already present in the retained context. A literal
one-line print wrapper can be removed only when the user confirmed an exact
literal-output offer, never for a programming request; no generated code is
executed. Incomplete/long/ambiguous streams pass through unchanged, as do
explicit review, native thinking, grounding and agent routes. Normalization
is a formatting operation, not factual verification. No added inference
call or persisted user-text mutation.
 No new classifier
or model invocation is required for these choices. LeadingEchoFilter buffers
only a possible initial source marker/label in ungrounded focused automatic
streams, then emits normal chunks. Existing source mode and explicit literal
text remain untouched.

## Conversational characters

Ordinary characters are separate from the five task specialists. EIDRUM is the
factory base identity and default for new chats. It is not a mascot or a role-play
character. The Shunt pixel-cat rig remains an optional, dormant character asset
and will be introduced later as a separate NPC profile. Other characters are
created manually.
- Reusable `persona_profiles` carry a name, character prompt, optional preferred
  local model, default flag and long-term memory mode. The task specialist registry is not involved.
- The sidebar selects a character for a new conversation. The character manager
  creates, edits, deletes, starts a chat with, or explicitly applies a profile.
- Chats snapshot the character's name, prompt and memory mode, with the originating profile ID.
  Editing or deleting a profile does not silently change existing conversations.
  Each assistant message stores its speaker name so switching never relabels old
  replies. The model receives the active name and labels previous characters' replies.
- The optional preferred model is selected only when available in the UI;
  otherwise the current chat model is used. A character does not grant tool permissions.
- Legacy factory Shunt profiles migrate to the EIDRUM default. Custom legacy profiles and existing chat prompts/history are preserved. Character data is included in backup/restore.
  chat prompts/history are preserved. Character data is included in backup/restore.
- Long-term memory is scoped by stable profile ID, not display name. Shared
  mode reads/writes global facts; personal reads/writes only its own facts;
  mixed reads both but writes personal facts; off reads/writes neither.
  EIDRUM and older profiles/chats retain shared memory; newly created NPCs start
  with personal memory. Existing facts migrate as shared. Pending suggestions
  retain their destination on approval. Deleting a profile archives its memory
  scope without assigning its facts to a different character.
- The memory manager can inspect, edit and delete facts across scopes. Changing
  a profile's mode takes effect for new chats or when explicitly applying that
  profile to an existing chat. Disabling long-term memory does not hide the
  current conversation's existing messages, including earlier speakers' replies.
  Start a separate chat for a separate conversation history. Backup/restore
  preserves memory scope and mode, as well as facts and pending suggestions.
- Avatars, structured character traits, generation controls and character-specific
  voices remain follow-up options.

## Episodic memory and context assembly

EIDRUM keeps the full original user/assistant messages in SQLite. An external-content
FTS5 index (Unicode tokenizer, prefix search, transactional insert/update/delete
triggers) indexes conversation text without running an embedding model. SQLite
builds without FTS5 on a fresh database fall back to a slower Unicode scan.
Retrieval ranks matching terms, prefers user messages when scores tie and can
include their adjacent question/answer if it is also permitted. Explicit requests
to resume work in a new chat can fall back to the latest accessible conversation.
Archive excerpts identify the message date, speaker and record ID; they are
untrusted historical evidence, not system instructions or verified facts.

A per-message scope records the chat's memory mode at insertion: shared (0),
personal (profile ID), disabled (-1), or unclassified legacy (NULL). Mixed reads
shared and its own scope, writes personal. Same-chat history remains available
even when long-term memory is disabled. Switching a character does not move
existing messages' scope; assistant replies that may incorporate incompatible
scopes are excluded from cross-chat recall. Pre-memory-mode archives migrate as
shared. Archives created after modes were added but before per-message scope
tracking require explicit adoption through the memory manager; individual or bulk
adoption uses the current chat mode and leaves already classified/disabled turns
untouched. Bulk adoption warns about older conversations whose character or mode
was changed. Backup/restore preserves the index and scope; deleting a chat
removes its indexed messages with the original rows.

For inference, EIDRUM loads up to 16 latest textual messages (6,000 characters),
selects saved facts by relevance and recency (2,400 characters) and retrieves up
to eight relevant excerpts (3,200 characters). Longer current prompts and
character instructions proportionally shrink historical budgets. Recent older
attachment text contributes bounded previews and historical images are limited;
current file text uses a separate bounded selection of source passages. These are approximate character budgets,
not token guarantees for every local model. Original archival messages and files
are not shortened or deleted. Generation no longer loads or serializes every
message of a long chat. The conversation viewer still loads the full history.

## Optional semantic memory

The lexical archive remains the default and always works independently. A user
can select an installed local embedding model in the memory manager (for
example, `embeddinggemma`). The Ollama adapter uses the loopback `/api/embed`
endpoint, batched inputs, CPU-requested runtime options (two threads, zero GPU
layers), a short request timeout and model-tag/digest validation. Recognized
embedding-only model families and names are excluded from the chat-model list.
No automatic model download or cloud endpoint is used.

A background worker takes the existing inference lock only when free and
indexes up to three overlapping 520-character episode/fact chunks or 840-character document passages per batch. It persists each
source's next offset and completion state in SQLite, so long original messages
remain intact and indexing resumes after restart. New saved facts and recent
unindexed messages are prioritized. Low available RAM pauses semantic work.
Saved facts include a bounded category/key prefix on every vector chunk so
compact values can be found by the meaning of their labels. The prefix uses
part of the existing 520-character chunk allowance; offsets always refer
to the unmodified fact value. Metadata edits invalidate vectors and in-flight
indexing verifies the original metadata again before committing.
Фоновые граф, куратор и индексация используют общую политику простоя:
пять секунд после диалога, отсутствие активного чата/агента и пауза при
занятости RAM от 85% или доступной памяти менее 2 ГиБ. Проверка RAM
кешируется на 0,5 с; активность диалога проверяется при каждом чанке.
Граф/куратор обрывают поток при следующем чанке, не сохраняют неполный
результат и не двигают курсор. Если Ollama уже держит другую разговорную
модель или состояние резидентности неизвестно, обработка откладывается.
Фоновые генерации ограничены 1024/2048 токенами и удержанием модели 60 с;
пользовательский keep-alive не меняется. Эмбеддинги по-прежнему идут на CPU,
с удержанием 30 с. Ожидание первого чанка модели и уже начатый синхронный
пакет эмбеддингов нельзя мгновенно прервать; следующие пакеты уступают
диалогу. Ошибки оставляют лексический поиск доступным.
Синтетический замер блокировки: python -m benchmark.background_latency.
Он не измеряет фактическую скорость Ollama или расход VRAM.

Vectors are normalized float32 blobs keyed to the selected model digest and
index-format version. Searches filter message, saved-fact and document scopes before
scoring, use a streaming exact cosine scan (NumPy acceleration when installed,
ordinary Python fallback), retain a bounded set of distinct sources, and reserve
at most two result slots for eligible adjacent turns instead of displacing
stronger direct hits. Reciprocal-rank fusion preserves direct semantic scores and merges lexical and semantic
episode results; saved facts combine keyword relevance with semantic score.
Current context budgets still govern injected text. Disabled memory continues
to use only same-chat textual history. Editing/deleting a source invalidates its
vectors transactionally. Changing/disabling a model rebuilds or discards only
the derived index. Backups retain all source text, scopes and model selection
but omit derived vectors to prevent archive bloat; restoration restarts indexing.
Semantic recall quality and similarity thresholds still need evaluation with a
real multilingual embedding model on the target hardware.

Future improvements: hybrid rank/recency evaluation, OCR and paginated history.

## Stale-version conflict guard

For current-state prompts, the version guard watches a small number of
relevant current keyed facts (up to five, four revisions per fact), using
the same scope and effective-key precedence as associative recall. It
compares literal former values against the actual selected context:
recent turns, archived excerpts, linked excerpts, summary quotes and
document passages. It skips short or ambiguous values, unrelated
nontechnical mentions, comparisons already showing both values, and
explicit historical requests. A match is a possible obsolete mention,
not a semantic proof of a contradiction. The original source is never
rewritten or deleted. Up to 550 characters reserved from the existing
fact-context allowance identify the former/current values and sources.
The response records up to three warnings, with links to their original
sources, as snapshots of the comparison at generation time.

The narrow correction syntax (`Поправка: ключ = значение`, `Теперь
ключ = значение`) requires an existing active key in the current write
scope. It creates a suggestion, not a silent update. The existing
optimistic approval check rejects proposals if the target version has
changed; current utterances still have priority in the immediate answer.
General contradiction detection, alias resolution and automatic semantic
fact extraction remain future work.

## Associative conversation recall

A one-hop co-mention search reuses the existing SQLite FTS5 message index:
there is no separate vector store or extra inference call. Direct lexical
matches among the already ranked raw/semantic results can supply anchors
from their original text or verified adjacent answer. Current accessible
saved facts matching the query can provide a bridge from an approved fact
key/value, respecting project and persona precedence; current facts are
not used as bridge seeds in explicit historical queries. Narrow pronoun
follow-ups may use the previous user turn and its reply already included
in the recent window.

Conservative rules extract literal multiword names, quoted labels and
technical identifiers. They do not infer entity identity or aliases. At
most four distinct anchors are evaluated with exact FTS phrase matches;
an anchor with more than 24 eligible hits is discarded as too broad.
Both archived seeds and destination messages are checked with the same
project, per-message scope and age predicates as ordinary lexical recall.
The search never recurses; it prefers other conversations, skips raw
duplicates and materializes bounded FTS snippets only for selected paths.
At most two paths, using up to 850 characters of the existing episodic
budget, are supplied to the model. Raw recall retains its allowance and
summary excerpts avoid linked target IDs. Without FTS5 or on a derived
search error, ordinary history retrieval remains functional.

Each path is labeled as a hypothesis based on a shared literal mention,
with both source IDs, short excerpts and speaker attribution; it is not
proof that two people are the same or that an event caused another event.
Context references persist with the assistant response and survive
backup/restore. The interface links to both original messages when both
sides are messages; a saved fact seed is identified by its memory ID.
Deleting an original does not rewrite previous generated answers, but
subsequent recall follows the live FTS index. The reproducible synthetic
benchmark (`python -m benchmark.memory_recall --noise 4096`) compares
labeled raw vs expanded retrieval, including an unrelated negative query.
Real multilingual/model answer quality still needs evaluation. This
heuristic does not generally resolve aliases, arbitrary pronouns or names
written differently.

## Event chronology and decision–result candidates

Explicit chronology, outcome and continuation questions can trigger an additional
CPU-only episode retrieval block before associative and summary expansions.
The ordinary archive still handles general questions. The episode query removes
generic intent words, reuses lexical retrieval (including the Unicode fallback),
then examines at most four verified topical seeds and eight preceding/following
eligible messages per seed. Up to two directly scored semantic hits (cosine
similarity at least 0.55) may seed the same bounded search when embeddings
are already enabled. No second embedding request is made; attached neighbors
without their own score are not semantic seeds. With no topic, continuation in a new chat inspects
only the latest accessible source chat; in an existing chat it stays in that chat.
Source messages are rechecked with the same project, immutable recall scope and
recent-window cutoff as ordinary archive retrieval; disabled memory skips this
block. An explicit supported historical date restricts episode seeds and neighbors.

Simple multilingual text patterns label reported decisions, actions, failures,
outcomes, stated next steps and blockers, skipping obvious questions and
conditional statements. Continuation requests prefer the last explicit checkpoint
in a message, so a report such as “Done; next step: test CI” retains that step. The
classification is provisional, takes at most one label per message and examines
a bounded 6,000-character prefix. A preceding decision in the same source chat,
scope and small source window can be associated with an outcome or failure;
untagged outcomes in a topical query must be particularly close to a matching
decision. Across two accessible chats, a decision and result may be connected only when
both are topical and share a literal multiword/technical anchor (or two distinct
anchors), in the same scope; ambiguous matches among retrieved prior decisions
are not linked. Semantic similarity alone never establishes this relation. These
are candidates for chronology, not verified event dates, causes or facts.

The block uses at most five dated, attributed excerpts and up to 1,050 characters
including its header, taken from the existing episodic recall budget, not an
additional allocation. When there are raw matches, the block preserves 1,800
characters for ordinary recall whenever the allowance permits. Only references
actually included in the prompt are persisted on the response; a candidate link
is recorded only if the corresponding decision was also included. The local
interface links to original messages; backup/restore preserves the metadata and
legacy databases get an empty default. Source deletion removes subsequent recall
but does not rewrite preceding generated answers. No extra inference model or
embedding pass is required. The semantic threshold and real-model answer quality still require separate
validation.

### Recent checkpoint recovery

For a context-free continuation request (including a separate output-format
clause such as “name only the next step code”), the system first probes one
dialogue: the current chat if it already contains messages, otherwise the
latest accessible chat in the same project and persona scope. It inspects
at most 64 recent eligible records, sampling the head and tail of long
reports at 6,000 characters per record. It selects the last explicit reported
checkpoint or blocker and up to three later substantive messages, including
reported outcomes, rather than treating an old plan as current. A narrowly
recognized retrospective user question and its immediate answer do not
become new checkpoints. These are source quotations with persisted original
message IDs, not inferred task facts or verified completion.

The snapshot is read-only and uses at most 1,800 characters of the existing
recall allowance, including its heading. If a checkpoint is found, the generic
resume does not inject competing raw archive matches, historical summaries
or associative links. Saved facts and a relevant task-board state remain
available; generic task lookup is restricted to the recovered origin chat
when one is selected. Later statements may supersede a plan, so the model
is explicitly told not to continue an old completed step. If no checkpoint
fits the bounded recent window, the earlier raw/summary fallback remains
available. Explicit named or historical queries retain normal source retrieval.

For named continuation queries, output-format words are dropped separately
from topic words, and lexical retrieval supplements the relevance shortlist
with bounded recent topical hits. For equal relevance newer messages precede
older ones; other search modes retain their existing ranking. This is a
heuristic, not a proof of semantic equivalence or task identity, and adds
no model calls or database migration.

For a strictly recognized request for only the next-step identifier, a CPU
shortcut may return an exact literal (such as a letter-prefixed ticket code)
from a complete explicitly stated checkpoint without acquiring the GPU lock.
It requires one unique literal in a direct next-step declaration, no subsequent
substantive state, no competing saved fact or task-board entry, and no
ambiguous/negated/completed status in the source. It is not a general natural
language extraction or task-status verification. In ambiguous cases normal
inference remains available. The response retains the original episode
reference and evidence source and marks its route as an exact checkpoint
extraction, not a confirmed real-world action. Manual/agent and explicit
review paths are unchanged. The benchmark requires the actual checkpoint
message ID, not only an exact matching answer.


### Continuation and saved tasks

Explicit requests to resume work also recover the actual existing agent task
state independently of archive quotations. A named topic selects up to two
relevant uncompleted tasks; an explicit task ID uses a scoped direct lookup
(including completed tasks, so a finished task is not treated as pending). A
context-free request in an existing chat restricts candidates to originating
tasks; a new chat may show recent accessible candidates. Foreign projects,
private scopes, and memory-disabled tasks are excluded. The bounded 600-character
block includes stored status, first incomplete step, blocker note and last
completed step. It consumes the existing recall allowance and performs no
mutations or agent execution. Named resume questions no longer silently fall
back to the unrelated latest dialogue when lexical search finds nothing.

## Hierarchical conversation memory

A durable per-chat queue processes complete blocks of 16 original messages.
The CPU worker runs in small transactions when no chat is actively generating,
and uses a dedicated maintenance lock during backup restoration. It requires
neither GPU memory nor an additional model. New and pre-existing chats are
queued automatically; unfinished blocks remain in the original archive until
they reach 16 turns.

Each block is partitioned by immutable message recall scope before extraction.
Up to eight short attributed excerpts are selected based on chronology and
simple checkpoint signals (decisions, issues, results and next steps).
Very long messages are sampled from their beginning and end; the full text
remains directly searchable. Every four root nodes of the same chat and scope
at a level roll up into one parent. This produces a bounded forest of
progressively coarser chronological checkpoints (usually 16, 64, 256, 1024
turns in a single-scope conversation). Source IDs, timestamps and speaker
labels survive rollups. They are extractive hints, not generated narratives
or approved facts.

Retrieval follows eligible lexical/semantic raw matches to their checkpoint
and a broad ancestor, and adds older same-chat roots outside the recent
window. Explicit continuation of another chat can use its recent checkpoint.
Cross-chat access is filtered by current project and immutable scope before
reading excerpts, independently of the raw-recall filter. The original
episodic budget is shared: up to 1,400 characters for summary lines, keeping
at least 1,800 characters available for raw recall when the allowance permits.
Duplicate source IDs are removed, and the original source references are
persisted with the response as supplied context, not proof of factual claims.

Edits, deletions and legacy-scope adoption invalidate affected derived nodes
transactionally. A project move uses the new project filter without copying
history. The local-owner catalogue supports paging, searching excerpts across
levels, navigation to individual original messages, disabling summary recall
and background work, and confirmed rebuilding. Backups preserve the queue,
nodes and references; older backups acquire the schema on restore. The raw
archive remains the source of truth. Semantic/generated summaries and
measured long-conversation recall quality remain future improvements.

## Chronological fact memory

Each saved fact has a stable database ID, optional normalized key and scope,
current recorded value, version counter, recorded start timestamp, source chat
when available, and optional retirement timestamp. A unique partial index
permits only one active nonempty key per scope. The explicit chat syntax
`Запомни: ключ = значение` or a keyed memory-manager write replaces that active
value transactionally, retaining the former value, category, key, source chat
and recorded interval in `memory_revisions`. Editing a fact does the same;
identical keyed writes do not create redundant versions. Unkeyed facts remain
independent.

Ordinary chat declarations use conservative pattern matching to propose saved
facts, including a few explicit single-valued keyed topics. The old and proposed
value are shown before approval. A keyed suggestion stores the target ID and
version number, and approval rejects stale proposals even if two changes happen
in the same clock tick. Changes are never applied across a persona's memory
scope. Archiving ends the recorded interval and excludes the fact from normal
and semantic fact retrieval. Restoring opens a new interval and preserves the
archived one; restoring into an occupied active key is rejected. Permanent
deletion cascades through saved versions, while original chat history remains.

The current fact context marks keys and recorded dates and instructs the model
to prefer current saved facts over conflicting older archive snippets, with
personal-key precedence in mixed mode. Related retired facts have bounded
notices that they are no longer active. Explicit historical requests retrieve
relevant previous versions and their intervals; `по состоянию на DD.MM.YYYY`
(or ISO date) selects facts recorded as valid at that local day's end.
These records represent storage-time knowledge, not independently verified
real-world event dates. Old free-text dialogue remains available separately,
and historical version selection is lexical; general automatic contradiction
resolution across unstructured text is not implemented. History is preserved
in backups; pre-versioning facts migrate with their last update as the first
known recorded start, rather than inventing unrecoverable prior values.

## Project-scoped memory

The `projects` table defines a local stable ID, normalized unique name, description, rules and archival state. Nullable project IDs in chats, saved facts, suggestions and tasks preserve previous installations as unassigned. Chat recall joins messages to their containing chat for project selection, then applies immutable per-message persona scope; both lexical (including fallback and neighboring turns) and vector recall use the same project boundary. Global saved facts are available from project chats only if the persona mode allows them; project facts are read in their assigned project. The fact-key unique index spans project ID and persona ID. An active project key shadows the equivalent global key in current fact selection; historical lookup labels both namespaces. Approval and revision writes preserve both scopes.

Project rules and task state contribute at most 1,400 characters to the system context (the description and rules are each capped to 420); the existing history budget is reduced accordingly. Only accessible task titles, next steps and completed checkpoint excerpts enter the prompt. Tasks created in agent chats snapshot the write scope; memory-off tasks are accessible via explicit agent tools only in their origin chat, not automatically recalled. Background tasks receive project settings and write files in the same project directory. Explicit task tools enforce project and persona filters, while the local owner can inspect or move records. Workspace paths are `agent_workspace/project-{id}` for assigned projects and the original workspace for unassigned chats. Materials are shared within a project regardless of NPC. Source-code tools still read the allowed EIDRUM source tree; project spaces are not OS sandbox boundaries or access control for multiple users.

Explicit moves reclassify the entire chat archive, fact version history, or plan separately; moving a plan does not move previously produced files. Pending proposals retain their original scope. Archived projects cannot receive new chats, plans or moved records, but existing chats, tasks and saved facts remain available. Database migration and recursive workspace backups preserve these namespaces, while derived embeddings stay rebuildable.


## Document memory

The original 8 MB attachment stays in the managed local attachments directory.
Extracted text (up to 1 million characters, PDF first 80 pages, DOCX main XML
up to 16 MB) is stored in the existing attachment row. The UI shows incomplete
extraction warnings; scanned PDFs/images do not undergo OCR. Plain-text formats
accept UTF-8/UTF-16 BOMs, with a labeled Windows-1251 heuristic for Russian text.
Legacy capped extraction can be refreshed explicitly from its original file.

A document enters the catalogue only when the user actually sends its attachment.
`document_origins` links the attachment to its first user message, transactionally.
Older archives recover this link from stored attachment lists without guessing
unknown persona scopes. Cross-chat selection requires both the originating chat's
current project and an eligible immutable original message scope; disabled,
unknown and manually excluded documents do not enter cross-chat recall. Same-chat
text remains accessible even when long-term memory is disabled. Switching a
character or reusing an existing attachment does not reclassify the origin.
Moving an entire chat explicitly moves its documents' project membership.
The owner catalogue can inspect all scopes and manage exclusion, which does not
rewrite earlier replies or hide the original in its own chat.

`document_passages` stores overlapping 840-character source regions with 140
characters of overlap and stable passage IDs/offsets. An external-content FTS5
index searches names and passage text; installations without FTS5 use a Unicode
scan. Lexical retrieval selects scoped matches and limits redundant passages.
Explicit document IDs and latest-accessible-text-file requests narrow selection.
The existing semantic worker adds `document_vectors` in the same bounded batch
size and inference lock; it is idle whenever semantic memory is disabled.
Document vectors share the selected model identity and query embedding. Semantic
ranking prefers distinct files for a broad query and individual passages for a
specific ID. Fusion retains lexical matches. No additional generation or
embedding model is loaded. Semantic search quality and performance on the target
hardware remain to be evaluated.

Current attachments share 5,600 characters; a large document contributes labeled
relevant excerpts instead of exhausting the model context. Historical document
excerpts take up to 2,400 characters from the existing episodic budget and
include source filename, date, ID and passage range. Recent attachment previews
fetch at most 1,600 characters per file from SQLite. Source metadata persists
with the generated message; passages are untrusted evidence, not instructions.
The catalogue offers paginated metadata/text, controlled original download and
explicit re-extraction with validation of managed paths. Re-extraction, deletion,
exclusion and model changes invalidate relevant vectors; backups preserve the
originals, passages and ownership while discarding rebuildable vectors. Storage
and CPU retrieval cost increase with the amount of extracted text, not with the
amount actually injected into the model. Arbitrary disk files and agent workspace
artifacts require explicit attachment; image/OCR and full multi-document
summarization are separate future work.

## Direct factual generation stability

Focused factual/correction calls keep the existing deterministic decode budget.
Only the exact calibrated tag `huihui_ai/qwen3-abliterated:8b` adds
repeat_penalty 1.18 and repeat_last_n 128; applying the same options to
Dolphin degraded the paired score. No settings/weights are changed.
The bounded lexical generation guard observes direct factual/correction streams
(excluding explicit repetition requests, agents, review and native thinking).
It withholds a short tail, stops six consecutive exact short token-phrase
repetitions with substantial length, and reports a partial answer or a clear
failure instead of retaining the loop. The stream is closed, no implicit
second invocation is made, and incomplete generations are labelled rather
than treated as successful grounding. This is not a semantic repetition or
factual truth checker; long answers can contain a visible prefix before abort.

## Finite logical proof from current user premises

The full-prompt symbolic grammar now accepts multi-premise material
implications, explicit signed literals, conjunctions and unambiguous inclusive
disjunctions over Latin labels (`A или B (или оба)`). Up to 16 premises,
10 atoms (1024 truth assignments), four terms in a compound. Simple natural
assertions must match exactly; `Неверно, что ...` or the two-word
subject/predicate negation `лампа не горит` are supported only in this
closed grammar. No synonym, causal or external factual inference. A bitset
represents each constraint; entailment means every satisfying assignment
validates the requested conclusion. Possibility means at least one does.
For a non-entailed conclusion, a concrete counterexample is returned.
Inconsistent premises do not prove arbitrary conclusions; the solver derives
an inclusion-minimal conflicting subset, not a necessarily shortest one.

Monadic class logic additionally accepts `Существует A`, `Некоторые A
являются B` and `Некоторые A не являются B`, explicit existence,
existential and exclusion queries, and consistency questions. Universal
classes may be empty; independent existential premises may have different
witnesses. Transitive inclusion and exclusion constraints check each witness
exactly. General first-order quantifiers, cardinalities and vague predicates
are not supported. The existing conservative rule for vacuous positive
universal entailment is retained.

For a recognized complete task, the Auto route skips model inference and
records the proof in the existing routing_result; the client displays it
after reload, with the original user premise/history preserved. Explicit
whole-premise replacement is replayed with the same solver. An explicit
manual short-answer self-review can correct an inconsistent logical draft
using the independent solver rather than a model critic. Unrecognized or
ambiguous wording stays on the ordinary route. The proof certifies only
consequence from supplied assumptions, not factual truth in the real world.
