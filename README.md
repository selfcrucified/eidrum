<div align="center">

<img src="./docs/logo.svg" width="100" alt="EIDRUM">

# EIDRUM.

**A local-first, model-agnostic AI platform.**

HX Bureau · HX Noire

</div>

## Windows quick start

1. Install Python 3.12 and Ollama.
2. Clone [this repository](https://github.com/selfcrucified/eidrum).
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

## Upgrading an existing installation

Close the previous application before updating or renaming its folder. Keep the existing `data/`, `.venv/`, local models and ComfyUI files; run the updated `start.cmd`. The app updates built-in character labels and factory prompts without rewriting conversation contents or custom prompts. If using the default data directory rather than the launcher, the existing EIDRUM data directory moves into the HX Bureau folder only if the new location does not exist; other projects remain untouched. Existing backups remain readable.

## Local privacy

- Ollama cloud features are disabled in the local server configuration.
- No cloud model providers are configured.
- The application server binds to loopback only.
- Uploaded files and conversations remain in the local data directory.
- Chat history search and saved memory are local SQLite operations.
- No shell commands are executed from model output.
- Read-only local system diagnostics and process listing via psutil.
- Explicitly confirmed allowlisted Windows app launching and HTTP/HTTPS link opening.
- ZIP backup and restore for chat history, memory, personas, attachments, generated images and agent workspace; restore validates the archive and creates a pre-restore snapshot.
- Import ChatGPT data exports from ZIP or `conversations.json` through the backup dialog. Preview before import; active conversation branches and original timestamps are preserved, imported assistant turns are labeled `ChatGPT`, and duplicate conversation IDs are skipped. Attachment binaries are not copied yet; their locations remain visible as placeholders. For large exports split into numbered JSON parts, select all parts together. For ZIP files over 128 MB, extract and select `conversations.json` or all numbered `conversations-*.json` parts together.
- Automatic daily local backups with seven-copy retention; saved copies can be listed and downloaded in the backup dialog.

## Features

- Local Ollama adapter with streaming responses and model selection.
- SQLite chat history and authenticated loopback API. Full original conversations stay on disk; CPU-only indexed episodic recall searches eligible past chats automatically and supplies relevant excerpts with dates, speakers and record IDs. The recent dialogue, saved facts and retrieved excerpts have independent character budgets to control inference cost.
- Automatic hierarchical conversation memory: every 16 archived turns create an extractive checkpoint, and every four compatible checkpoints roll into a larger summary. Background CPU batches run without a second model, preserve original messages, and resume after restart. Summaries complement exact/semantic archive retrieval within the existing context allowance. Open **РџР°РјСЏС‚СЊ в†’ РљРѕРЅСЃРїРµРєС‚С‹ РёСЃС‚РѕСЂРёРё** to inspect the quotes, jump to the original message, pause indexing or rebuild the derived summaries. Project and NPC memory scopes remain isolated.
- Event chronology: explicit timeline and continuation requests retrieve dated decisions, actions, failures and reported outcomes from small scoped windows around older topical messages. Possible decision–result links are chronological candidates, not proven causes. The model receives short source excerpts and references within the existing recall budget; original message links persist with answers and backups. No additional inference model or VRAM allocation.
- Continuation: recover reported next steps/blockers and actual paused or unfinished agent tasks from eligible chats and project scopes. A context-free resume with a recent explicit checkpoint starts from that source and subsequent reported progress, not old summary hits; output-format clauses are not topic terms. The read-only snapshot scans at most 64 messages from one eligible dialogue (head/tail excerpts for long reports), excludes narrowly recognized retrospective question/answer pairs, and uses no extra inference. Without a checkpoint in that window, ordinary archive/summary recall remains available. An explicit request for only a reported next-step identifier can copy a single unambiguous literal directly from a complete, uncontested checkpoint, preserving its original source without invoking Ollama. Later progress, potentially competing saved facts/tasks, or an ambiguous declaration force the normal model path. Existing semantic results can seed episode retrieval; cross-chat decision/result candidates require explicit shared source anchors. The system never treats similarity as proof or automatically starts an archived task.
- Associative memory: relevant archived messages, their adjacent answers, current saved facts and narrow pronoun follow-ups can bridge to other conversations through exact shared names, quoted labels and technical identifiers. Up to two evidence paths are injected from the existing episodic context budget, with persistent links to the original messages. Co-mentions are not verified identities or causal relationships. No extra inference or graph database.
- Optional local semantic memory for old messages, saved facts and document passages. Select an installed Ollama embedding model via **РџР°РјСЏС‚СЊ в†’ РџРѕРёСЃРє РїРѕ СЃРјС‹СЃР»Сѓ**; for example, install one with `ollama pull embeddinggemma` and refresh the list. Indexing resumes automatically in small CPU batches and pauses under RAM pressure. Hybrid retrieval retains lexical matches, searches for paraphrases and preserves character memory scopes. Disabled by default; no model is downloaded automatically.
- EIDRUM is the default local conversational identity. The Shunt mascot rig remains optional and will return later as a separate character profile.
- Optional agent mode using Ollama native tool calling, with bounded multi-step loops and transparent execution traces.
- Sandboxed local agent tools: system status, process list, project search, project file reading, safe arithmetic and create-only workspace artifact creation. No shell, overwrite, delete or source-tree write access.
- Editable long-term memory with four modes per conversational character: shared, personal, mixed (reads shared and own facts, writes own), and off. EIDRUM and existing profiles retain shared memory; new NPCs default to personal. Conservative non-sensitive suggestions require explicit approval; `Р—Р°РїРѕРјРЅРё:` saves directly to the chatвЂ™s configured memory scope. The memory manager can inspect and edit shared and personal facts, including archived character scopes.
- Background model-assisted memory curation: an idle-time worker scans new user messages in bounded batches, rotates fairly across chats, selects text-capable local models, and extracts durable profile/preferences/project decisions and recurring workflows. If local inference is unavailable, conservative source-exact rules still create reviewable suggestions. Every suggestion requires explicit approval; nothing is auto-saved. Every candidate must cite an exact user-authored message excerpt and pass source-ID, quote, confidence and sensitive-content checks. Approved facts retain their source quote and message ID; duplicates are skipped. Curation is explicit and never silently writes facts.
- Versioned saved facts with optional stable keys, active/archived state, recorded validity intervals, prior versions, conflict-aware suggestions and historical/date queries. Explicitly write a keyed fact with `Р—Р°РїРѕРјРЅРё: РѕСЃРЅРѕРІРЅРѕР№ РєРѕРјРїСЊСЋС‚РµСЂ = RTX 3060 Ti` (spaces around the equals sign). Writing the same key in the same scope creates a new version instead of adding contradictory current facts. The memory manager displays previous versions, archives/restores facts and allows permanent deletion of facts and their versions.
- Version conflict guard: when a selected excerpt includes a literal former value of a relevant versioned fact, current-answer context names the old and current values and their source references. The UI displays possible stale mentions; no history is deleted or rewritten. Explicit corrections to an existing scoped key (`РџРѕРїСЂР°РІРєР°: РєР»СЋС‡ = Р·РЅР°С‡РµРЅРёРµ`) create a confirmation-required proposal. Historical queries retain old values without current-state warnings.
- Local project spaces: create a named project with its goal and rules in **РЈРїСЂР°РІР»РµРЅРёРµ РїСЂРѕРµРєС‚Р°РјРё**, select it in the sidebar, and create or explicitly move a chat. Cross-chat recall (both lexical and semantic) stays inside that project; global saved facts remain available according to persona scope. Project facts have independent keys and revisions. The task board and agent workspace are project-specific, and bounded project context includes recent plan checkpoints. Use `Р—Р°РїРѕРјРЅРё СЂРµС€РµРЅРёРµ: РєР»СЋС‡ = Р·РЅР°С‡РµРЅРёРµ`, `Р—Р°РїРѕРјРЅРё РѕС€РёР±РєСѓ: ...`, and `Р—Р°РїРѕРјРЅРё РїСЂРѕРіСЂРµСЃСЃ: ...` to record project knowledge without another inference call. Projects and their data survive backups and restore.
- Create your own named NPC profiles, choose a preferred local model, select a character before starting a chat, and explicitly switch characters without relabelling earlier messages.
- Safe Markdown rendering, inline formatting, lists, links and syntax-coloured code blocks.
- Code copy controls.
- Search through chat titles and message content.
- Local attachments: PNG, JPEG, WEBP, GIF, TXT, Markdown, CSV, JSON, source files, PDF and DOCX.
- Image attachments are passed to vision-capable Ollama models such as Qwen2.5-VL.
- PDF text extraction via pypdf; DOCX text extraction via the standard library.
- Local document memory: after sending a file, its extracted text is split into overlapping passages and indexed by SQLite FTS5 (no additional model required). The optional embedding worker indexes the same passages and shares one query embedding with conversation/fact retrieval. Find relevant files from prior chats in the same project and allowed persona scope; ask about a filename, a subject, `Р”РѕРєСѓРјРµРЅС‚ #123`, or the latest accessible text document. Retrieved document references persist with the assistant response. **РџР°РјСЏС‚СЊ в†’ Р”РѕРєСѓРјРµРЅС‚С‹ Рё РІР»РѕР¶РµРЅРёСЏ** lets the local owner search, preview, download originals, open originating chats, re-extract text and exclude files from cross-chat recall.
- Offline Russian speech-to-text via Vosk small model.
- Hands-free voice conversation mode with silence detection, automatic turn-taking, and local system-voice playback.
- Local system speech playback through Windows/WebView speech synthesis.
- ComfyUI local image generation with the installed `DreamShaper8_pruned.safetensors` checkpoint (512вЂ“768 px, 5вЂ“30 steps).
- HX Noire interface.

## Local intelligence regression benchmark

Run `python -m benchmark.evaluate --models MODEL1 MODEL2` from the repository
root with installed Ollama models. The runner compares 15 deterministic core
questions directly and through EIDRUM, six arithmetic-plan cases and five isolated memory scenarios,
records model digests, latency, throughput, provenance and failures, and supports
routing/grounding ablations. See [benchmark documentation](benchmark/README.md).
It does not read personal history, download models or execute generated code.

## Evidence and source attribution

With **Источники** enabled, selected local evidence is marked with turn-specific
references such as `[E1]`: user statements, saved records, older assistant
replies, historical fact versions, document excerpts, tentative links, task
checkpoints and current tool results. The model is asked to separate supplied
data from conclusions and uncertainty. References that were not issued for this
turn are replaced in the streamed answer and recorded as warnings. Citation-like
text from archived messages and files cannot issue new references. The interface
shows source type, a short captured excerpt and navigation to the original record
or fact history where available. Invalid references and URLs absent from supplied
evidence are flagged, as are narrow first-person and selected passive completion claims with no matching
successful tool call in the current turn. Such claims receive a server-authored
warning in the answer as well as in the evidence panel. Calculator output and unavailable live
sources have deterministic provenance.

This is not independent fact-checking: a real source can be incorrect, a model
can cite it for the wrong claim, a URL may exist without having been verified,
and the action check is heuristic. A bounded CPU-only literal audit compares
explicit cited dates, versions, direct quotations and current RAM/CPU readings
with the corresponding delivered fragment or structured tool field. Missing
values are warnings, not verdicts; approximate, conditional and derived claims
are not verified, and matching literals do not establish meaning or truth. The local model has no internet verification
tool in this pipeline. No extra inference pass is needed. The chat send API
accepts `grounding: "auto" | "on" | "off"`; auto marks actual retrieved evidence
and explicit evidence/tool/review turns, while ordinary unsupported dialogue
remains streamed normally. Turn off **Источники** for literal text/citation tasks.

## Dialogue quality and error correction

The active character controls the tone, not factual accuracy. Short, clearly
standalone factual requests and jokes avoid unrelated archive excerpts.
Explicit corrections retain the previous question and disputed assistant reply
as unverified data, not a continuation example. Empty reactions keep a small
recent window. The original chats and archive are untouched; explicit recall,
projects, attachments and manual/special routes retain their context paths.
Focused factual and correction replies use temperature 0 when native thinking
is not selected. This is a conservative language-pattern heuristic and prompt
contract, not an external fact checker or a guarantee of correct answers.

### Short conversational turns

For a clear immediately preceding offer, a short confirmation (including
Russian `д`/`дв`) is interpreted as consent to that offer in inference only;
the original user message remains stored. Ambiguous choices and isolated
abbreviations get a small deterministic clarification without GPU inference
instead of guessing or claiming action.
Short follow-ups retain the nearest dialogue rather than retrieving unrelated
archive excerpts. Brief emotional reactions and requests for another joke
quote nearby unverified replies as data so the model need not imitate them.
Long revisions, explicit recall, projects, attachments, source requests and
manual/agent routes retain their context paths.

On focused automatic turns with no evidence, a small streaming filter removes
leading invented evidence-label metadata even across chunk boundaries. It
does not edit existing history, remove markers inside normal prose, or affect
explicit source/literal-text mode. Prompt heuristics and the filter cannot
guarantee relevance, truth or humour.

## Local symbolic reasoning

In Auto, follow-up changes such as “а от 300?”, “а если 20%?” and “перепроверь ответ” can replay a recent supported arithmetic task exactly, without model inference. This is a bounded same-chat grammar, not unrestricted multi-turn reasoning. Ambiguous changes ask instead of guessing.

Automatic routing can answer a small, well-defined class of self-contained
questions without inference: exact percentages/changes/ratios, batch yield
and rework counts, one-variable linear equations, class inclusion/exclusion,
elementary implications, partial-order puzzles and numeric results of a
restricted literal Python expression language. It uses exact rational arithmetic,
transitive closure, bounded subset search and AST interpretation, never
`eval`, `exec`, subprocesses or arbitrary model-generated code.

Results include a stored tool trace with the applied rule and supporting
steps. Defined contradictions, zero denominators and ambiguous discrete
counts/orderings are reported explicitly. The matcher intentionally rejects
unsupported phrasing, unclear participant names, compound logical premises
and unsupported code instead of silently inventing an interpretation.
Explicit recall, attachments, manual routing and agent mode retain their
normal paths. This is a narrow verified solver, not a general natural-language
mathematical proof engine; other problems still depend on the language model.

## Model-assisted arithmetic plans

For self-contained quantitative questions beyond the closed solver, the explicit
experimental **План (эксп.)** mode can ask the existing chat model for a
small JSON arithmetic plan; default Auto leaves this step off. EIDRUM extracts
and numbers literal values from the user's current text. Ollama constrains
the plan output to a JSON schema; the model selects references and previous
step results in an
allowlisted expression DAG. A validated plan is evaluated with exact
rational arithmetic. No model-supplied constants, arbitrary Python,
general agent tools, external fact lookups or dedicated unit conversion operators are provided.
Invalid, incomplete, ungrounded or unsupported plans trigger one ordinary
model response with a visible fallback status. Ordinary chat, memory,
attachments, explicit review and manual/agent mode keep their existing paths.

The numeric output is conditional: arithmetic and source references are
checked, but the model's interpretation of the problem is not independently
verified. Results include the source literals, each operation, intermediate
values and the final number. A concise answer still carries the conditional
status in the UI. See the six-case `--suite plans` benchmark for separate
measurements of correct answers, accepted plans and fallbacks.

## Adaptive chat routing

The composer mode **Авто** (default) selects a conservative, CPU-only strategy:
ordinary dialogue, short social turns, memory-focused questions, complex
requests needing review, or explicitly requested local data. Short greetings
keep recent dialogue and saved facts but skip archive/embedding lookup.
Memory-focused turns shift up to 1,200 characters of the existing context
budget to recall. An exact expression such as “посчитай (12*8)/4” runs the
existing sandboxed calculator without model inference or the GPU lock.
Explicit local status, process and project-source read requests can run one
allowlisted read-only tool; its actual result is shown and supplied to the model.
Failed reads return the actual error without asking the model to invent an answer.
Narrow requests for unsupported live weather/sensor readings return an honest
source-unavailable response instead of asking the model to invent data.

Use **Чат** to retain regular retrieval and manual review settings without
automatic routing, or **Агент** for the existing expanded, bounded agent tools.
Automatic routing never grants the model a tool schema or permits it to
write workspace files or mutate task plans. The selected route and tool result
are recorded in chat history. Intent detection is intentionally heuristic, not
a semantic classifier; rephrase ambiguous requests or select a manual mode.
Local model selection is still required by the chat API as the base model.

Open **Автомодель** in the composer to optionally assign installed local
models to fast replies, coding, deep analysis and image attachments. With no
text specialist assigned, the base model is used. A fast specialist will not
displace a warm base just to answer a greeting. A configured specialist is
selected for one turn, with the actual selection shown in the message trace;
the base model and character instructions stay unchanged. Fixed/manual and
agent requests and pinned character text models remain authoritative.
An attached image can temporarily use the configured (or only recognized)
vision model without changing the text model. The switch is opt-in for text;
no model is automatically downloaded or claimed to be faster without testing.

### Measured model role recommendations

With Ollama idle, compare at least two already-installed text models:

```bash
python -m eidrum.model_calibration --models huihui_ai/qwen3-abliterated:8b dolphin3:8b --output calibration.json
```

Open **Автомодель → Подбор по бенчмарку**, choose the resulting JSON, and
preview. Only models whose installed tag and manifest digest match the
report are considered. **Подставить рекомендации** fills recommended roles
in the editor; enabling and saving dispatch remain explicit separate actions.
Weak results or an inconclusive comparison leave existing role settings
untouched. This test uses 16 synthetic tasks per model, with direct Ollama
responses and thinking disabled. It is not a full intelligence benchmark,
vision test, or evaluation of EIDRUM's memory and tools. Reports are local;
no downloads, database writes, or code execution are needed. See
[calibration methodology](benchmark/README.md).

## Adaptive native thinking (experimental)

The composer has **Мышление: Выкл. / Авто / Всегда**. Auto is the composer default; existing API calls without a mode still default
to off. Auto uses a single native thinking pass on recognized standalone facts, explicit corrections,
deep analysis and complex debugging/review/refactoring requests,
only if the selected local model explicitly advertises the capability.
Always requests thinking for normal text inference even in manual chat.
The adjacent **Глубина: Авто / Быстро / Средняя / Глубоко** selects a
512, 1024 or 2048-token ceiling for both reasoning and final answer, only
on turns eligible for native thinking. Automatic depth uses explicit
brief-thinking requests for 512, ordinary eligible requests for 1024,
and explicit deep/multi-step or long, explicitly coding requests for 2048.
Always defaults to 2048; a manual depth selection overrides the heuristic.
A short answer-format request alone does not lower reasoning depth.
These are experimental ceilings, not performance claims; there is no extra
classifier or routine escalation/retry to a higher budget.

Native thinking replaces implicit complex-request self-review; an explicit
self-review request takes priority. Deterministic answers, agents, tool
preflights, plan routes, attachments and vision stay on their existing paths.
An unsupported/unknown capability does not invoke thinking. If native thinking
fails before any answer content, the server retries ordinary generation once;
after visible content, there is no duplicate generation. An incomplete
answer is labeled as such. Only final-answer text is streamed and archived;
the interface shows stages and whether native thinking was observed, not its
transcript. This is not a correctness guarantee.

To compare the same 12 synthetic code/logic tasks on/off (24 cases total),
use a new report filename on an idle Ollama:

```bash
python -m eidrum.thinking_calibration --model huihui_ai/qwen3-abliterated:8b --output thinking-calibration.json
```

The paired test uses equal 1024-token budgets and alternates the order.
To compare all three depth ceilings plus a non-thinking baseline, use:

```bash
python -m eidrum.thinking_calibration --model huihui_ai/qwen3-abliterated:8b --output depth-calibration.json --sweep
```

This runs 48 direct probes. The off baseline uses the maximum 2048-token
ceiling. Open **Автомодель → Подбор по бенчмарку** to preview the depth report.
An exact installed tag+digest must match; scores are recalculated and a
budget is suggested only when it gains accuracy without losing any
previously correct case, with all probes completed and observed thinking.
Accuracy wins, then smaller tested ceiling. The preview does not change
settings or activate thinking. The native thinking speed/quality benefit on
the target PC has not yet been measured: Desktop Commander timed out again.
The feature remains off by default. See [benchmark documentation](benchmark/README.md).

## Chat self-review

Choose **Проверка** in the message composer: **Авто** (default) responds to explicit
requests such as “проверь свой ответ” and explicit complex reasoning requests in automatic routing; **Всегда** reviews text replies; **Выкл.**
keeps the normal one-pass stream. The same loaded model checks the draft against
the supplied conversation and retrieved evidence. If it finds a repairable
problem, it gets one revision and one recheck. A disputed repair stays visible
with an uncertainty warning instead of silently reverting to the initial flagged draft.
Only the selected answer is saved,
with the review status; intermediate drafts and reviewer output are not messages.
Uncertain, incomplete or failed reviews are clearly labeled. Image-containing
context, agent-tool turns and oversized reviews are skipped. This is a local
consistency check, not independent factual verification or a guarantee of accuracy.

## Local model setup

Ollama models can be stored outside the repository by setting `OLLAMA_MODELS`. Keep `OLLAMA_NO_CLOUD=1` enabled or set `{"disable_ollama_cloud": true}` in `%USERPROFILE%\.ollama\server.json`.

For optional multilingual semantic retrieval, install `embeddinggemma` with `ollama pull embeddinggemma`, then select it under **Memory / Semantic Search**. The embedding worker runs on CPU and yields to chat inference; it does not reserve the GPU.

For Russian dictation, the Vosk model is stored under `voice_models/vosk/`. Set `EIDRUM_VOSK_MODEL` to an ASCII path if needed. On Windows the launcher also looks for `K:/EIDRUM_VOICE/vosk-model-small-ru-0.22` and accepts the previous installation location during migration.

See [the measured local VRAM profile](benchmark/VRAM_PROFILE.md) for the RTX 3060 Ti context-size observations and safe default.

On the tested 8 GiB RTX 3060 Ti, the verified Ollama profile is `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, and `OLLAMA_CONTEXT_LENGTH=8192`. These are user-level Windows environment settings; see the measured profile for VRAM and EIDRUM memory-test results. The Q8 KV cache uses less memory than FP16 with a small potential precision trade-off.\n\nOllama keeps the most recently used chat model resident for 10 minutes by default to reduce repeated cold starts. Set `EIDRUM_OLLAMA_KEEP_ALIVE` before launching EIDRUM to change this (for example `5m`, `20m`, or `0` to disable retention). Image generation explicitly unloads Ollama models before taking the GPU.

For image generation, ComfyUI runs locally on `127.0.0.1:8188`. The installed checkpoint is `DreamShaper8_pruned.safetensors` in `models/checkpoints`. The local checkpoint is kept outside Git because of its size. ComfyUI uses the RTX 3060 Ti CUDA runtime; Ollama and ComfyUI inference are serialized to avoid competing for 8 GB of VRAM.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m unittest discover -s benchmark -p "test_*.py" -v
node --check eidrum/web/app.js
```

## Current limitations

- Automatic memory suggestions use conservative phrase matching; suggestions require explicit user approval. Single-valued declarations (name, residence, explicitly described main computer) may propose a keyed replacement. General unstructured contradictions are not silently merged; use a stable key or manually edit/archive the fact. History begins when version tracking is installed; previously overwritten values cannot be recovered from the facts table itself. Recorded intervals represent when EIDRUM stored a value, not verified dates of real-world changes.
- Episodic recall uses Unicode lexical/prefix matching and optionally local semantic embeddings. Semantic quality depends on the selected model, indexing coverage and similarity cutoff; neither method guarantees perfect recall. Without a local embedding model, or if it fails, lexical search remains available. Explicit continuation requests in new chats can recover the latest accessible dialogue. New messages have persistent memory scopes. Older archives from versions that supported scopes but did not record per-message ownership can be enabled in the memory manager per chat or all at once, with explicit confirmation; unclassified messages still remain searchable within their own chat.
- Semantic indexing covers classified message text, saved facts and passages from eligible sent text attachments, not disabled/unclassified cross-chat history, tool traces or image contents. Backups preserve originals and the model selection, not the derived vectors; vectors rebuild after restoring. The local exact vector scan is bounded in RAM by batches; search time still grows with archive size.
- Historical context is bounded by approximate character budgets, not exact model-specific token counts. Current user text is retained; current text attachments share a 5,600-character context allowance (short attachments are included whole; large ones supply labeled relevant passages). Earlier image binaries are capped; earlier text attachments in recent turns contribute bounded previews. Retrieved document excerpts use up to 2,400 characters taken from the existing episodic recall budget, not an extra model context allocation.
- Image generation requires the separately downloaded local checkpoint; the checkpoint is not bundled in Git.
- Hands-free voice mode depends on microphone permissions and an available local Ollama model.
- The current Vosk Russian model is compact and may be less accurate than larger speech models.
- Voice playback uses local system voices available to WebView.
- Attachments retain original files (up to 8 MB each). Text extraction is limited to 1 million characters per file, PDFs to the first 80 pages, DOCX main XML to 16 MB. Incomplete extraction is labeled; older capped extracts may be refreshed from the original. PDF extraction performs no OCR on scanned pages, and images are not indexed by content. Agent workspace files are not automatically added to document memory; attach them explicitly.
- DOCX extraction reads document text, not complex layout, comments or embedded objects.
- No cloud services or remote inference providers are implemented.
- Agent mode has narrowly scoped write access only for creating new MD/TXT/JSON/CSV files in the isolated workspace. It cannot overwrite or delete files, modify source code, execute shell commands or change system settings.

### Project memory boundaries

Existing conversations, facts and work plans are initially unassigned. Unassigned chats recall other unassigned chats only; facts outside projects are global according to the character's memory mode. Selecting all chats in the sidebar creates unassigned new chats; use a specific project to create within it. Moving a chat explicitly reclassifies its whole conversation archive, without moving saved facts, proposals, plans or files. The memory manager and task board allow separate fact/plan moves; a fact's complete version history follows it. Archived projects retain existing conversations, files and memory; new chats and plans and incoming moves are blocked until restoration. Existing facts can still be corrected. Workspace materials are shared within a project, not private per NPC. The project is a memory namespace, not a multi-user security sandbox; manual owner interfaces can inspect all scopes, and read-only source tools continue to inspect EIDRUM's own allowed source tree. No automatic project classification of old chat history or arbitrary disk ingestion is performed. Sent documents belong to their originating chat and its first user-turn memory scope; moving the chat moves the document recall namespace, while reusing the attachment never changes its original persona scope. Unsent uploads are not catalogued or recalled. Document exclusion stops automatic recall from other chats without deleting the original or previously saved responses.
