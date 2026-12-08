# RTX 5060 render smoke test

The [extended render measurement](./rtx-5060-extended.md) covers a separate four-scene hybrid timeline with 832 × 480 generation and a 1080p export.

Measured on Windows with Python 3.11.15, an NVIDIA GeForce RTX 5060 (8,151 MiB), and the local hardening work based on ShortsFlow `382a393` and GPUFlow `229a313`. The isolated ComfyUI instance used CUDA PyTorch 2.11.0 with its node cache disabled. The workload used FLUX.2 Klein 4B, Piper `en_US-lessac-medium`, and FFmpeg. Each run rendered two 256 × 256 scenes with seed 743 and a separate job store.

| Policy | Render time, run 1 | Render time, run 2 | Sampled device VRAM, run 1 | Sampled device VRAM, run 2 |
| --- | ---: | ---: | ---: | ---: |
| `stage_batching` | 52.125 s | 41.532 s | 7,422 MiB | 7,423 MiB |
| `sequential` | 51.234 s | 41.219 s | 7,434 MiB | 7,424 MiB |
| `resource_aware` | 42.156 s | 41.125 s | 7,382 MiB | 7,439 MiB |

All six videos passed narration and media checks, preserved scene order, and probed at 6.103 seconds. VRAM was sampled once per second at the device level. Baseline usage ranged from 1,464 to 1,582 MiB. The fixed policy order and two repeats limit comparisons. This workload covered real diffusion frames and CPU camera motion. It provides no throughput estimate for larger resolutions or other video engines.

## FLUX.2 to LTX-Video handoff

A separate two-scene `stage_batching` run used CPU camera motion for the first scene and LTX-Video 0.9.8 Distilled FP8 for the second. The final video passed media, narration, and scene-order checks. Render time was 73.828 seconds, the GPUFlow run lasted 67.562 seconds, and device VRAM reached 7,395 MiB in one-second samples. The native trace recorded eight completed tasks and a 42.906-second dependency critical path through the second scene. Model loads inside the ComfyUI process were unverified. This single run verifies the hybrid path for the tested configuration.

## Reproduce

Use a dedicated ComfyUI instance, with its node cache disabled and FLUX.2 weights installed. Configure `STUDIO_COMFY_ROOT` and `STUDIO_COMFY_URL` for that instance. Install the Piper voice and make `ffmpeg`, `ffprobe`, and `nvidia-smi` available on PATH.

```powershell
$env:STUDIO_COMFY_MANAGE_MEMORY = '1'
python -m benchmarks.run_real --output .\benchmarks\local-rtx-results --repeats 2
```

The output directory contains per-job telemetry, sample times, video and caption artifacts, and `summary.jsonl` with video digests. `--video-engine ltxv-distilled` replaces the second camera-motion scene with a real image-to-video workload when LTX-Video weights are installed.
