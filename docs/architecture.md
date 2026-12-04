# ShortsFlow Architecture (`docs/architecture.md`)

## Overview
ShortsFlow combines FastAPI, SQLite WAL, React, and a detached single-GPU worker. Engine adapters call local services over HTTP or launch subprocesses. GPUFlow handles resource admission, stage execution, and checkpoints.

```mermaid
flowchart TD
  UI[React 18 Studio UI] --> API[FastAPI REST + SSE + /metrics]
  API --> CFG[Typed StudioConfig]
  API --> ST[SQLite WAL Store + Migrations]
  ST --> W[Detached GPU Worker + File Lock]
  W --> PIPE[ShortsFlow Domain Pipeline]
  PIPE --> RT[Runtime Orchestration Core / GPUFlow]
  RT --> RES[ResourceManager & Model Residency]
  RT --> CP[Job-scoped checkpoints]
  RT --> TE[JSONL traces + SQLite counters]
  TE --> API
  RT --> ENG[EngineAdapter Protocol]
  ENG --> O[Ollama LLM]
  ENG --> C[ComfyUI FLUX.2 / LTX-Video]
  ENG --> F[FreeVideo MiniMax H3]
  ENG --> L[External Lip-Sync CLI / Warm Server]
  ENG --> T[Kokoro-82M / Piper CPU TTS]
  PIPE --> FF[FFmpeg assembly]
```

## Module Boundaries
- **Domain & Delivery (`studio/routes.py`, `studio/schema.py`, `studio/pipeline.py`, `studio/media.py`):** Series/Episode documents, prompt translation, narration/caption timing, FFmpeg assembly, and `.zip` export bundles.
- **Persistence & Job Lifecycle (`studio/store.py`, `studio/worker.py`):** SQLite WAL store with `user_version` migrations, optimistic revision concurrency, bounded retry with backoff (`waiting_resource`, `retry_wait`), persistent cancellation (`cancel_requested`, `cancelled`), and crash recovery.
- **Domain-Agnostic Runtime (`studio/runtime/` → extracted as `gpuflow`):** Task DAG validation, explicit job state machine, stage-level digest checkpoints, resource leases & model residency, 3 comparable scheduler policies (`sequential`, `stage_batching`, `resource_aware`), and structured JSONL/Prometheus telemetry.

Audio, prompts, first and optional last frames, and clips pass artifact references and metadata through task results. The worker restores completed stages from job-scoped checkpoints and assembles the final video in timeline order. Automatically generated assets use the input-keyed content cache. Selected takes are checked again when copied into the job directory.

The API can restart while the worker continues processing. The worker holds a filesystem lock, refreshes its heartbeat during jobs, and stops claiming new jobs on shutdown. ComfyUI-wide cleanup requires a dedicated service and `STUDIO_COMFY_MANAGE_MEMORY=1`.
