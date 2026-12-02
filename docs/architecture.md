# ShortsFlow Architecture (`docs/architecture.md`)

## Overview
ShortsFlow is a **modular monolith** built with FastAPI + SQLite (WAL) + React 18 + a detached single-GPU worker. All heavy AI inference engines run strictly out-of-process over HTTP or CLI, preserving an **Apache-2.0** core and deterministic VRAM handoffs on 8 GB consumer GPUs.

```mermaid
flowchart TD
  UI[React 18 Studio UI] --> API[FastAPI REST + SSE + /metrics]
  API --> CFG[Typed StudioConfig]
  API --> ST[SQLite WAL Store + Migrations]
  ST --> W[Detached GPU Worker + File Lock]
  W --> PIPE[ShortsFlow Domain Pipeline]
  PIPE --> RT[Runtime Orchestration Core / GPUFlow]
  RT --> RES[ResourceManager & Model Residency]
  RT --> CP[StageCheckpointStore + Digest Cache]
  RT --> ENG[EngineAdapter Protocol]
  ENG --> O[Ollama LLM]
  ENG --> C[ComfyUI FLUX.2 / LTX-Video]
  ENG --> F[FreeVideo MiniMax H3]
  ENG --> L[External Lip-Sync CLI / Warm Server]
  ENG --> T[Kokoro-82M / Piper CPU TTS]
  ENG --> FF[FFmpeg Assembly]
```

## Module Boundaries
- **Domain & Delivery (`studio/routes.py`, `studio/schema.py`, `studio/pipeline.py`, `studio/media.py`):** Series/Episode documents, prompt translation, narration/caption timing, FFmpeg assembly, and `.zip` export bundles.
- **Persistence & Job Lifecycle (`studio/store.py`, `studio/worker.py`):** SQLite WAL store with `user_version` migrations, optimistic revision concurrency, bounded retry with backoff (`waiting_resource`, `retry_wait`), persistent cancellation (`cancel_requested`, `cancelled`), and crash recovery.
- **Domain-Agnostic Runtime (`studio/runtime/` → extracted as `gpuflow`):** Task DAG validation, explicit job state machine, stage-level digest checkpoints, resource leases & model residency, 3 comparable scheduler policies (`sequential`, `stage_batching`, `resource_aware`), and structured JSONL/Prometheus telemetry.
