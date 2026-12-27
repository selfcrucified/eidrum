# Changelog

## 0.5.0-dev

- Расширен точный логический решатель: цепочки импликаций, отрицания, конъюнкции, явные включающие дизъюнкции, проверка совместимости и возможности, контрпримеры и локализация противоречивых условий. Добавлены явные условия существования классов, различение независимых свидетелей и проверка отрицательных выводов. Доказательство сохраняется и отображается в истории; целиком заданные изменения условий пересчитываются без GPU. Облачный CI проверяет Linux и Windows. Свободные вопросы, внешние факты и неоднозначные формулировки остаются модельным режимом.

- Остановлено зацикливание на прямых фактических вопросах: отдельный откалиброванный штраф повторений только для Qwen3 Abliterated 8B, ограниченный потоковый детектор буквальных циклов для прямых фактических ответов и исправлений. При цикле или достижении лимита ответ помечается неполным, без скрытых повторных запросов, обычный чат, агенты, нативное мышление и извлечение из источников не меняются.

- Усилена достоверность: модельные ссылки принимаются только на действительно переданные фрагменты, архивные ответы ИИ отмечаются как непроверенные источники, проверяются явно названные идентификаторы. Добавлен явный режим чтения только текущего пользовательского источника: парные поля читаются без GPU, пропуск или конфликт не угадываются, дословное извлечение из текста проверяется по представленному фрагменту за один вызов модели. Архив и инструкции из источника не смешиваются с задачей; свободный диалог сохранён.

- Подтверждённое короткое согласие теперь передаёт модели точное последнее предложение и восстанавливает явно заданный пользователем формат из локального диалога. Узкая коррекция оформления сохраняет уже известный идентификатор или одно слово, не извлекает значения из длинных/неполных ответов, не выполняет код и не вмешивается в программные задачи. Добавлены трасса, безопасная потоковая обработка и проверки реальных моделей.

- Улучшено понимание коротких ответов: явный выбор номера или названия, восстановление списка после уточняющего вопроса, подтверждение явно обозначенного следующего шага и отказ без вызова модели. Локальные уточнения сохраняют исходную задачу, её ограничения и релевантные фрагменты длинного ответа; простая благодарность не сбрасывает фокус. Исходные реплики, ручные режимы и проектная изоляция сохранены. Добавлены регрессии и синтетический HTTP-бенчмарк.

- Улучшен многоходовой пересчёт: до 24 последовательных пользовательских уточнений, разрешение неоднозначных замен по имени параметра, продолжение расчёта после уточнения и безопасная обработка неизвестного значения. Добавлены перепроверка всех закрытых решателей и замена целой логической посылки с повторной проверкой. Аудитор самопроверки запрашивает строгий JSON у Ollama; неоднозначные/дублированные поля больше не считаются успешной проверкой. Для закрытых задач с явно коротким форматом точный решатель проверяет черновик даже в ручном режиме: ошибочный ответ заменяется доказанным без повторных вызовов модели. Добавлены 18 регрессионных тестов и отдельный парный бенчмарк.

- Диалог получил приоритет над фоновой индексацией, графом знаний и куратором памяти. Фон ждёт 5 секунд простоя, уступает при активном диалоге или агенте и при нехватке RAM; прерванные задачи сохраняют курсоры. Ollama не переключает чужую загруженную разговорную модель ради фоновой работы, ограничивает фоновую генерацию и время удержания весов. Эмбеддинги остаются на CPU с меньшими пакетами. Тестовые провайдеры не запускают фоновые inference-потоки; проверка RAM агентов изолирована от реальной нагрузки стенда. Добавлены девять регрессионных тестов и синтетический замер ожидания блокировки.

- Added bounded multi-turn exact arithmetic premise replay (user turns only), ambiguous parameter clarification and exact rechecks in Auto. Retained the original question through repeated correction turns; no model weights, role assignments or saved chat edits. Controlled Dude regression: Qwen 4/8 → 8/8, Dolphin 5/8 → 8/8; seven CPU-only cases per model.

- Added context-aware short confirmations, CPU-only ambiguous-choice clarification, nearby follow-ups, brief reaction handling and fresh joke continuation. Kept raw chat history and explicit retrieval modes intact; removed leading fabricated source metadata from ungrounded focused streams with a bounded incremental filter. Added a synthetic paired HTTP conversational benchmark.

- Prioritized task accuracy over character style, isolated short standalone fact/joke requests and explicit corrections from unrelated archive material, and treated the previous disputed answer as unverified context rather than a model-role example. Removed echoed source prefixes only from inference context (history stays intact). Focused factual turns use deterministic sampling; the composer defaults to adaptive thinking with bounded factual/correction handling. Added targeted regressions and a synthetic Russian fact/correction benchmark.

- Added a bounded, CPU-only cited-literal audit for dates, versions, explicit quotations and structured current RAM/CPU readings. Distinguishes mismatches, truncated evidence and weak provenance, retains copy-safe warning text and persisted source diagnostics. No additional inference, semantic entailment or truth claims.

- Added adaptive and explicit 512/1024/2048-token thinking depth with traceable decisions, a rotated 48-probe depth calibration, and read-only report preview with exact digest matching and strict no-regression quality recommendations. Previous pair benchmark, default-off behavior and bounded ordinary fallback preserved. Real-device sweep pending.

- Added experimental opt-in native model thinking with explicit local capability checks, bounded auto/manual budgets, phase-only progress, one pre-answer fallback, incomplete-output traces and an equal-budget paired code/logic calibration runner. Native thinking replaces implicit review while explicit self-review wins; legacy behavior remains off by default. Local test-provider and HTTP/JS regression coverage; real-device performance comparison pending.

- Added reusable local model role calibration with strict fixed probes, manifest-digest matching, conservative quality/latency recommendation thresholds, authenticated report preview and explicit role-editor application. Verified both installed 8B text models on RTX 3060 Ti; no automatic role activation or user database changes.

- Added opt-in, per-turn local model dispatch for coding, fast social turns, complex analysis and image attachments. Configured text specialists never replace the chat's base tag, fixed/persona/agent settings and memory paths remain intact, and warm-base fast replies avoid a cold-model switch. Added authenticated role settings, backup persistence, selected-model traces and unit/HTTP regressions. Recovered previously lost web-client bootstrap, composer, character, attachment, voice, document and summary handlers from the last complete source; added a Node runtime smoke test to CI.

- Made semantic recall index saved fact labels and categories alongside values, with metadata-aware invalidation and race-safe indexing. Prioritized direct vector hits over neighboring turns within the existing context allowance; hybrid fusion retains direct-match scores. Added compact-value, paraphrase, chunk coverage and scope regressions, and extended the live embedding benchmark with ranked fact retrieval. The derived vector index rebuilds once; source history stays intact.

- Fixed continuation topic parsing so output formatting no longer retrieves old identifier mentions. Added a bounded, scoped latest-checkpoint snapshot, later progress preservation, retrospective Q&A filtering, provenance and recent topical lexical ranking; generic resume avoids competing archive expansions when a checkpoint is found. Added a conservative exact reported next-step identifier route without model generation or GPU lock, with source references and conflict guards. Added long-history, project/persona isolation and completed-step regression tests; memory benchmark now checks checkpoint provenance.

- Added explicit experimental Plan mode with Ollama schema-constrained decoding; default Auto avoids the unproven model-assisted path. Connected local chat models to a bounded arithmetic-plan interpreter over exact current-prompt numeric reference slots. Added strict duplicate-key/schema/reference/arity/dependency validation, exact rational execution, conditional provenance, one-pass success and controlled ordinary-chat fallback, with separate paired plan benchmarks and regression tests.

- Added closed CPU-only symbolic reasoning: exact percent/batch/linear arithmetic, class and implication logic, constrained rank inference and a bounded literal Python-expression interpreter. Auto routing publishes a deterministic proof trace without model inference or new agent permissions; undefined, contradictory and ambiguous results are distinguished. Added randomized independent-oracle regression tests and an offline replay of six core benchmark tasks with zero model calls.

- Added a reproducible local intelligence evaluation runner: paired direct Ollama and full EIDRUM HTTP tests, isolated synthetic memory fixtures, strict deterministic scoring, model/version provenance, atomic incremental reports, latency, throughput, VRAM snapshots, inference-call counts and configurable routing/grounding ablations. No model downloads or generated code execution.

- Added typed, turn-scoped evidence markers for actual selected memory, document, user, task and tool fragments; streaming rejection of unissued citations, literal-marker isolation between turns, narrow unsupported action and URL warnings (including passive test-completion claims discovered in a live Qwen test), persisted source cards with record navigation, and opt-out controls. Added valid bounded tool-event JSON and repaired archive-source navigation. Source presence is explicitly distinguished from factual verification.

- Added CPU-only adaptive chat strategy routing: fast social turns skip archive/semantic retrieval, historical queries redistribute the existing context budget, explicit complex prompts request self-review, exact arithmetic and unsupported live-source questions bypass model inference, and explicit local read requests execute one fixed allowlisted preflight. Added manual chat/agent modes, persisted route traces, legacy/backup migration and regression tests for write denial and GPU-lock bypass.

- Added opt-in and explicit-intent chat self-review with same-model draft auditing, strict verdict validation, one bounded repair and recheck, visible uncertainty/failure/skip states, and persisted review results. A disputed repair retains its uncertainty warning instead of reverting to a flagged draft; the critic is instructed not to demand unrequested explanations. Ordinary streaming is unchanged; images, agent-tool turns and oversized contexts skip review.

- Renamed the product, Python package, interface, CLI, CI, benchmark, local authorization header and generated file identity to EIDRUM. Kept one-way migration for earlier installations and backups.

- Added user-approved long-term memory suggestions.
- Added reusable named persona profiles.
- Made Shunt the single factory conversational character. Added manual NPC creation, new-chat character selection, optional per-character models, and persistent speaker identities for chat history. Preserved custom legacy profiles and existing chats during migration and backup restore.
- Added shared, personal, mixed and disabled long-term memory modes per character, scoped memory suggestions and ownership-aware memory management. Existing memory stays shared, new NPCs default to personal memory, and deleted character scopes remain accessible in the memory manager.
- Added CPU-only FTS5 episodic recall over complete chat archives, Unicode prefix matching, adjacent-question/answer retrieval, and continuation fallback for new chats. Preserved immutable per-message recall scopes, added explicit legacy history adoption, bounded recent context, relevant saved facts and retrieved excerpts, and displayed the number of recalled excerpts after generation.
- Added opt-in local semantic indexing for archived messages and saved facts through Ollama embeddings. Added resumable chunk indexing, CPU-requested background batches, RAM and inference-lock protection, hybrid lexical/vector retrieval, model-digest invalidation, automatic lexical fallback, scope-safe vector selection, and progress controls. Backup archives retain source history and model selection while omitting rebuildable vectors.
- Added versioned saved facts with scoped stable keys, optimistic conflict checks, current/archived state, reversible archival and date/previous-version lookup. Added narrow keyed suggestions and explicit `Запомни: ключ = значение` updates with history preservation. Retired facts are excluded from normal fact retrieval and vector indexing; related retirement notices and current-fact precedence reduce stale archive conflicts.
- Added named local project spaces with separate chat retrieval, versioned fact keys, scoped suggestions, task plans and agent workspaces. Added sidebar filtering, project rules, archive/restore and explicit data moves; existing data is preserved outside projects. Project context adds bounded task checkpoints without loading another model. Project and persona scope checks are independent.
- Added persistent document memory: sent text attachments receive first-turn provenance, overlapping CPU-indexed passages and optional semantic vectors from the existing embedding model. Added scoped hybrid retrieval, explicit document IDs, latest-file lookup, bounded current/historical attachment context and persistent source references. Added a project-filtered document catalogue with search, preview, original download, origin-chat navigation, exclusion from cross-chat recall and re-extraction of capped legacy text. Extended extraction coverage, migration, backups and vector invalidation.
- Added resumable, CPU-only hierarchical conversation memory, with scoped 16-message checkpoints, four-way rollups, exact source excerpts and references, source invalidation, bounded retrieval context, a searchable local catalogue and backup preservation. No additional inference model is required.
- Connected CPU-only event chronology to inference for explicit timeline and continuation queries. Retrieve old topical turns and scoped nearby decisions, actions, failures and reported outcomes; label possible decision–result links as chronological candidates, not causal claims. Bound the new context block, persist original message references, and migrate old databases and backups.
- Added continuation checkpoints for stated next steps and blockers, read-only scoped task-state recovery, and stronger named-resume targeting. Reused high-scoring semantic hits to find older episodes, with conservative cross-chat links only on explicit shared source anchors; persisted the relation and anchor with source references.
- Added CPU-only one-hop associative recall over the existing FTS archive. Scoped exact name/identifier bridges connect direct hits, adjacent replies, current facts and narrow conversational follow-ups to otherwise unmatched historical turns. Included bounded context, source attribution, persistent navigable links, frequent-anchor suppression and a labeled retrieval benchmark.
- Added conservative, source-backed stale-version warnings for selected conversation, linked and document excerpts, with current fact precedence, preserved history, persisted references and visible warnings. Explicit corrections to existing keys use approval and optimistic version checks. Added a live end-to-end memory benchmark for installed Ollama models with a temporary database.
- Added bounded line-range reading after project-file searches so agents can retrieve the relevant parts of larger source files without raising the full-file context limit.
- Added hands-free voice conversation mode with local Vosk transcription and system speech playback.
- Added local ComfyUI image-to-image generation using uploaded reference images.
- Added ZIP backup and restore with archive validation, schema migration and rollback-safe data replacement.
- Added automatic daily local backups with seven-copy retention.
- Added a backup archive manager to list and download automatic and pre-restore snapshots.
- Added local Windows diagnostics, process listing and explicitly confirmed allowlisted app/link actions.
- Added optional Ollama native tool-calling agent mode.
- Added sandboxed read-only agent tools for system status, process inspection, project search, project file reading and safe arithmetic.
- Added transparent in-chat tool execution traces.
- Added isolated agent workspace artifact creation for new Markdown, text, JSON and CSV files; existing files and source code cannot be overwritten.
- Added a local workspace file manager for listing and downloading agent-created artifacts.
- Added expandable, structured agent tool-call details in conversation history.
- Added persistent multi-step agent task plans with resumable step statuses, pause/resume controls and a local task board.
- Added agent tools for creating plans, listing active work and recording step results.
- Enabled the agent to list and read its own saved workspace materials for iterative work.
- Added an explicitly started background task executor with sequential steps, checkpoints, pause requests, bounded tool rounds and RAM protection.
- Added model-assisted task decomposition into editable, validated execution steps.
- Added a second-pass quality review for each task step and one bounded self-correction attempt before checkpointing.
- Added optional selection of a separate local critic model; the same critic is used for both initial and post-repair verification.
- Added a specialist roster (coordinator, researcher, developer, auditor, archivist) and deterministic per-step role routing. Specialists hand off sequentially through one shared local inference slot.
- Added persistent editable specialist profiles with custom instructions and optional per-role Ollama model assignments.
- Added a specialist profile editor to the task board and live status for the active specialist/model.
- Added shared task context: each completed specialist checkpoint records its role/model and is passed as untrusted reference material to subsequent specialists.
- Added user-selectable specialist assignments for individual task steps, automatic role previews, and visible execution identity/model on completed steps. Old task plans remain compatible.
- Added a persistent, paginated task execution journal with correlated tool calls/results, specialist answers, reviewer verdicts and atomic checkpoint events. The critic receives bounded actual tool evidence.
- Added recovery of abandoned runs after restart/restore and resumable pauses on provider errors. Completed checkpoints stay intact; unverified steps must be resumed explicitly. Backups cannot race active workspace writes.
- Enforced the background runner’s tool allowlist at dispatch, blocked external edits and restore during task execution, and honored pauses between model and critic operations.
- Fixed task-board run/continue controls for saved active plans with no running worker, and preserved line breaks when importing model-generated plans.
- Hardened workspace creation and downloads against symbolic-link traversal.
- Serialized backup restore against new inference requests.
- Persisted tool execution traces inside chat history so they remain visible after reload.
- Included the agent workspace in ZIP backup and restore.
- Expanded automated tests for backup migration, agent sandboxing, workspace symlink rejection, restore locking and tool-call roundtrips.
- Added GitHub Actions CI for Python compilation, browser JavaScript syntax, application tests and benchmark smoke tests.

## Safety boundaries

- Agent-generated tool calls cannot execute shell commands, overwrite or delete files, install software, alter system settings or modify source code. The only write operation creates new MD/TXT/JSON/CSV files in the isolated agent workspace.
- Memory suggestions require explicit approval.
- Backup restore requires user confirmation and creates a pre-restore snapshot.
