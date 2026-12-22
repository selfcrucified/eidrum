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

Ran the real local EIDRUM HTTP generation path against Qwen3 Abliterated 8B with the 8192-token default context and Q8_0 KV cache:

| Case | Exact result | First visible token | Decode speed |
|---|---:|---:|---:|
| Cross-chat associative link | pass | 15.89 s (cold) | 58.8 tokens/s |
| Current fact version | pass | 2.58 s | 67.4 tokens/s |
| Persona memory isolation | pass | 2.22 s | 63.0 tokens/s |
| Long-history resume | pass | 2.53 s | 70.1 tokens/s |

Result: **4/4 strict cases passed**. The cross-chat case retrieved its linked source; the current-fact case returned the current version rather than the old one; the isolation case did not reveal the private persona fact; and the long-history case recovered the expected next-step code using 11 summary sources. This is a small deterministic smoke benchmark, not a general model-quality score.

## GPU scheduling policy

EIDRUM serializes chat, agent inference, semantic indexing and image generation through one GPU lock. Before ComfyUI starts, Ollama models must be unloaded and the empty model list verified. If Ollama cannot be queried, an unload fails, or a model remains resident, image generation stops rather than risking concurrent VRAM allocation. Before chat inference, EIDRUM asks ComfyUI to free its models.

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
