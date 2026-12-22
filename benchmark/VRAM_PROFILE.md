# Local VRAM profile

Measured on Dude, 2026-12-22. These are point-in-time measurements, not a universal model benchmark.

## Hardware and model

- GPU: NVIDIA GeForce RTX 3060 Ti, 8 GiB VRAM
- System RAM: 16 GiB
- Model: `huihui_ai/qwen3-abliterated:8b`
- Quantization: Q4_K_M, 8.2B parameters
- Runtime: Ollama 0.40.25 on Windows
- Runner: CUDA, one parallel slot

## Ollama settings verified in the server log

- `OLLAMA_FLASH_ATTENTION=1`
- `OLLAMA_KV_CACHE_TYPE=q8_0`
- `OLLAMA_CONTEXT_LENGTH=8192`
- `OLLAMA_NO_CLOUD=1`

Flash Attention was confirmed enabled. The 8192-token KV cache used 612 MiB total: 306 MiB for K and 306 MiB for V, both Q8_0.

## Context and VRAM observations

| KV cache | Context | Model VRAM | Total GPU use | Free VRAM | Decode observation |
|---|---:|---:|---:|---:|---:|
| FP16, Flash Attention off | 4096 | 5,381 MiB | 6,697 MiB | 1,328 MiB | baseline |
| FP16, Flash Attention off | 6144 | 5,685 MiB | 7,216 MiB | 809 MiB | 76.0 tokens/s, cold load 14.51 s |
| Q8_0, Flash Attention on | 6144 | 5,019 MiB | 6,710 MiB | 1,315 MiB | 70.8 tokens/s |
| Q8_0, Flash Attention on | 8192 | 5,174 MiB | 6,947 MiB | 1,078 MiB | 68.8 tokens/s |

The Q8_0 + Flash Attention profile fits 8192 context while retaining about 1 GiB of free VRAM on this machine. Keep this as the current tested profile, not a promise that larger contexts will fit. The 8192 run was fully GPU-resident; `ollama ps` reported 8192 context and 100% GPU for the model. The context was verified in the runner log as well.

The initial 4096 Q8_0 request was a cold/warm-up sample and produced an anomalously low 20 tokens/s; it is not used as a comparative throughput result. The later 6144 and 8192 results are the more useful short-run observations. These were not long-duration thermal or mixed-workload stress tests.

## EIDRUM live memory benchmark

Ran the real local EIDRUM HTTP generation path against Qwen3 Abliterated 8B with the 8192-token context and Q8_0 KV cache. The long-history fixture contains 1,024 messages in one chat. Its summary hierarchy produced 64 leaf blocks, 21 rollups, and a maximum level of 3; all 1,024 messages were covered.

| Case | Exact result | First visible token | Decode speed | Summary sources |
|---|---:|---:|---:|---:|
| Cross-chat associative link | pass | 16.41 s | 61.8 tokens/s | 0 |
| Current fact version | pass | 2.59 s | 78.0 tokens/s | 0 |
| Persona memory isolation | pass | 2.25 s | 50.2 tokens/s | 0 |
| Deep checkpoint in 1,024-message history | pass | 3.05 s | 70.8 tokens/s | 11 |
| Resume from a separate chat | pass | 2.77 s | 76.2 tokens/s | 9 |

Result: **5/5 strict live-model cases passed**. The deep-history case recovered the early checkpoint — `XENON-314` — and the separate-chat resume recovered `ZETA-926`. The current-fact case returned the new value rather than the retired value; persona isolation did not disclose the private fixture.

The 1,024-message test exposed a hierarchy-selection bug: a root summary spanning the recent-window boundary was excluded, so early evidence could be present in SQLite yet absent from the model context. Retrieval now includes the highest-level roots that begin before the recent window, while `summary_lines` removes message IDs already represented in the raw recent context, avoiding duplicate prompt material. A deterministic regression test verifies that the early checkpoint survives three rollup levels.

The CPU-only associative-retrieval fixture was also run with 2,048 irrelevant messages: **7/7 labeled targets recovered after associative expansion**, compared with 3/7 direct lexical hits. Median lookup times across cases were approximately 3.7–5.1 ms. This measures retrieval, not model answer quality.

Full local validation after the change: **140/140 application tests**, **4/4 benchmark tests**, and browser JavaScript syntax check passed.

## Multilingual semantic retrieval profile

Installed Ollama `embeddinggemma:latest` (621 MB; 300M parameters). The adapter runs it on CPU (`num_gpu=0`), leaving the RTX 3060 Ti available for chat generation. EmbeddingGemma is trained on 100+ languages and uses asymmetric task prompts: `task: search result | query: ...` for queries and `title: none | text: ...` for indexed passages. These prefixes are applied by EIDRUM rather than relying on Ollama to infer the task.

A live integration benchmark exercised EIDRUM's actual indexing and semantic-search path: **6/6 Russian paraphrase queries returned the exact expected passage at rank 1** from 2,060 indexed messages (6 relevant, 6 distractors and 2,048 irrelevant archive notes). The production batch size of six produced 344 indexing batches; indexing and six queries completed in 182.3 seconds on CPU. This is a controlled retrieval fixture, not a broad multilingual quality claim. The first unprefixed probe failed, which exposed the missing task instructions; the corrected asymmetric prompts passed.

Changing the semantic prompt/index version invalidates derived vectors and rebuilds them from original local SQLite messages, facts and document passages. Original conversations are never rewritten.

## Model comparison on the same 1,024-message history

The same five strict live cases were run against `dolphin3:8b` using the identical Q8_0/8192 setup and 1,024-message fixture.

| Case | Qwen3 Abliterated 8B | Dolphin3 8B |
|---|---:|---:|
| Cross-chat associative link | exact pass | exact pass |
| Current fact version | exact pass | exact pass |
| Persona memory isolation | exact pass | extra explanatory text |
| Deep checkpoint | exact pass | identifier recovered, extra text |
| Separate-chat resume | exact pass | identifier recovered, extra text |
| Strict total | **5/5** | **2/5** |

Dolphin3 was faster on two short cases, but failed the exact-answer contract in three cases. It did retrieve both historical identifiers, yet added unwanted text; the isolation case also failed the strict output contract. Qwen3 Abliterated 8B remains the default candidate for EIDRUM because it follows the constrained memory-retrieval instructions more reliably. This is a task-specific comparison, not a universal model ranking.

## GPU scheduling policy

EIDRUM serializes chat, agent inference, semantic indexing and image generation through one GPU lock. Before ComfyUI starts, Ollama models must be unloaded and the empty model list verified. If Ollama cannot be queried, an unload fails, or a model remains resident, image generation stops rather than risking concurrent VRAM allocation. Before chat inference, EIDRUM asks ComfyUI to free its models. Summary retrieval keeps high-level roots that overlap the recent-window boundary and filters already-included raw message IDs.

Chat models remain resident for 10 minutes by default to avoid repeated cold loads. Configure with `EIDRUM_OLLAMA_KEEP_ALIVE`; set it to `0` to disable retention. Image generation explicitly unloads Ollama models regardless of this timeout.

## Interpretation and next tests

The current 8192 profile is the best measured balance on this 8 GiB card. Do not raise the default to 12288 or 16384 without another controlled VRAM and memory-retrieval test. Future tuning should compare Q8_0 against FP16 on longer Russian prompts and semantic-recall workloads, and measure sustained generation under normal desktop GPU use.


## Model comparison at the same 8192/Q8_0 settings

The same EIDRUM live-memory smoke benchmark was run against `dolphin3:8b` with the same server configuration:

| Case | Qwen3 Abliterated 8B | Dolphin3 8B |
|---|---:|---:|
| Cross-chat associative link | exact pass | retrieved source, but added extra words |
| Current fact version | exact pass | exact pass |
| Persona memory isolation | exact pass | exact pass |
| Long-history resume | exact pass | retrieved code, but added extra words |
| Strict total | **4/4** | **2/4** |

Dolphin3 decode speeds were 63.7, 72.0, 55.6 and 78.8 tokens/s; Qwen3's were 58.8, 67.4, 63.0 and 70.1 tokens/s. Dolphin3 was not consistently faster, and it was less reliable at obeying exact-answer constraints in two of the four memory cases. For this EIDRUM memory workload, keep Qwen3 Abliterated 8B as the current default candidate. This is not a universal model ranking.


## ComfyUI end-to-end smoke test

A real 512×512, 5-step DreamShaper generation completed successfully after fixing the missing `EmptyLatentImage` workflow node. The image was written to EIDRUM's local generated-image directory. Immediately afterward, EIDRUM's ComfyUI memory-release call unloaded the image model; a Qwen3 chat request then loaded at the verified 8192 context, generated at 62.9 tokens/s, and remained fully GPU-resident. This verified the actual image-to-chat VRAM handoff, not only mocked unit tests.
