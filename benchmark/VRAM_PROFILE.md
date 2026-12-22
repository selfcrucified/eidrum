# Local VRAM profile

Measured on Dude, 2026-12-22. These are point-in-time measurements, not a universal model benchmark.

## Hardware and model

- GPU: NVIDIA GeForce RTX 3060 Ti, 8 GiB VRAM
- System RAM: 16 GiB
- Model: `huihui_ai/qwen3-abliterated:8b`
- Quantization: Q4_K_M, 8.2B parameters
- Runtime: Ollama 0.40.25 on Windows

## Context observations

| Context | Model VRAM (`/api/ps`) | Total GPU use | Free VRAM | Observation |
|---:|---:|---:|---:|---|
| 4096 | 5,381 MB | 6,697 MB | 1,328 MB | Restored as the normal operating setting |
| 6144 | 5,685 MB | 7,216 MB | 809 MB | 128-token sample generated at 76 tokens/s; cold load took 14.51 s |

The 6144 run increased total GPU use by about 519 MB and left less than 1 GiB free. This is too little headroom for a reliable default when Windows, browsers, display acceleration or ComfyUI may also use the GPU. Keep 4096 as the default on this 8 GiB card.

The 8192 context was deliberately not attempted: the 6144 run already left only 809 MB free. Do not infer that 8192 will fit.

## Scheduling policy

EIDRUM serializes chat, agent inference, semantic indexing and image generation through one GPU lock. Before ComfyUI starts, Ollama models must be unloaded and the empty model list verified. If Ollama cannot be queried, an unload fails, or a model remains resident, image generation must stop rather than risk concurrent VRAM allocation. Before chat inference, EIDRUM asks ComfyUI to free its models.

Chat models remain resident for 10 minutes by default to avoid repeated cold loads. Configure with `EIDRUM_OLLAMA_KEEP_ALIVE`; set it to `0` to disable retention. Image generation explicitly unloads Ollama models regardless of this timeout.

## Interpretation

The 76 tokens/s result is a single short-run observation at 6144 context, not a controlled comparison with 4096. It does not justify trading away VRAM headroom. Future tuning should test Flash Attention and quantized KV cache in an isolated run, then compare long-context retrieval quality and generation speed while monitoring total VRAM and system RAM.
