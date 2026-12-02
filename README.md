<div align="center">

# ShortsFlow

### Resource-Aware Multimodal AI Orchestration & Local-First Video Studio

Turn a story idea into multi-episode animated shorts, explainers, or hybrid multi-scene series with consistent characters & locations, multi-speaker studio voices, 1-to-1 voice-synced subtitles (or pure subtitle-free cinema), auto-ducking music, and publish-ready exports — **running 100% locally on an 8 GB VRAM GPU (or GPU-free in Demo Mode)**.

[![License](https://img.shields.io/badge/License-Apache_2.0-f59e0b.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11+-3776ab.svg?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-18-61dafb.svg?logo=react&logoColor=111)](https://react.dev/)
[![GPU](https://img.shields.io/badge/VRAM-8_GB_Ready-22c55e.svg?logo=nvidia&logoColor=white)](#hardware--quality-profiles)
[![CI](https://github.com/DenizEryilmaz/ShortsFlow/actions/workflows/ci.yml/badge.svg)](https://github.com/DenizEryilmaz/ShortsFlow/actions/workflows/ci.yml)

[Features](#key-features) •
[Screenshots](#interface-preview) •
[Architecture](#architecture) •
[Quality & 8 GB Reality](#hardware--quality-profiles) •
[Quick Start](#quick-start) •
[API Highlights](#api-highlights) •
[Model Licenses](#third-party-engine--model-licenses) •
[Roadmap](#roadmap)

<br />

<img src="./docs/screenshots/series-hub.png" alt="ShortsFlow Series Hub" width="96%" />

</div>

---

## Why ShortsFlow?

Most local AI video tools stop at generating a single 5-second clip from a prompt. Producing an actual **short film or multi-episode series** requires far more: consistent characters and locations across shots, distinct voices for every character, captions locked 1-to-1 to spoken timing (or clean subtitle-free dialogue), background music that ducks smoothly during speech, disciplined VRAM handoffs across engines, and a real storyboard editing workflow.

**ShortsFlow** bridges that gap by combining a full dark-studio web UI (`Series → Episode → Scene`) with a resilient, SQLite-backed **3-phase local GPU pipeline** — with **zero cloud API costs**, **strict Apache-2.0 core hygiene**, and **full ownership** of your projects and media.

<details>
<summary><strong>Türkçe Özet için tıklayın</strong></summary>

<br />

**ShortsFlow**, yalnızca 8 GB VRAM ve 16 GB RAM’e sahip yerel bilgisayarlarda çok bölümlü kısa animasyon dizileri, açıklayıcı videolar ve hibrit çok sahneli yapımlar üretmenizi sağlayan **Apache-2.0** lisanslı açık kaynaklı bir prodüksiyon stüdyosudur. Tutarlı karakter/mekan referansları, çok karakterli **Piper CLI + Kokoro-82M (Apache-2.0)** seslendirmeleri, 1-1 sesle senkronlu altyazılar (veya altyazısız sinema modu), 3 fazlı GPU bellek yönetimi, harici dudak senkronu adaptörü (`Ditto / MuseTalk / LivePortrait`) ve yayına hazır YouTube Shorts / Reels / TikTok dışa aktarımıyla tamamen yerel çalışır.

</details>

---

## Interface Preview

### 1. 3-Stage Episode Workspace & Visual Storyboard
Plan scripts (or expand 15–30s dramatic beats into multi-shot coverage via AI), inspect a horizontal visual storyboard with per-stage readiness indicators (`Audio · Frame · Clip`), assign per-shot hybrid engines (`dialogue / action / camera / hero`), switch alternate takes, detect stale assets when text changes, and navigate scenes with keyboard shortcuts (`J` / `K`, `Ctrl+Z` undo, debounced auto-save).

<p align="center">
  <img src="./docs/screenshots/episode-storyboard.png" alt="ShortsFlow 3-Stage Episode Workspace and Storyboard" width="96%" />
</p>

### 2. Video Library, Delivery Theater & Publish Pack
Browse all completed episodes by series or aspect ratio (`9:16`, `16:9`, `16:9-480p`, `1:1`), binge-watch sequentially with **Marathon Watch**, download `MP4` / `SRT` / full `.zip` bundles, and generate YouTube Shorts / TikTok / Reels titles, hooks, descriptions, and hashtags with one click.

<p align="center">
  <img src="./docs/screenshots/delivery-theater.png" alt="ShortsFlow Video Library and Delivery Theater" width="96%" />
</p>

---

## Key Features

### Production Hierarchy & Series Bible
- **`Series → Episode → Scene` Organization:** Group multi-episode shows under a unified **Series Hub** with progress tracking, episode grids, cast & set roster, and sequential **Marathon Watch**.
- **Inherited Series Bible:** Configure visual style (**10 curated styles** including *Clay Stop-Motion*, *2D Animation*, *Anime Cel*, *Noir Comic*, *35mm Cinema*, and *Documentary* — each with built-in 20s TR/EN previews), aspect ratio (`9:16`, `16:9`, `16:9-480p`, `1:1`), language, narrator voice, transition style, caption mode (`shorts`, `classic`, `minimal`, `none`), and background music once — every new episode inherits them automatically.
- **5-Step Creation Wizard:** Guided flow from story idea → interactive style previews → AI cast & location proposals → format & duration presets (`35s Shorts`, `5m Short`, `30m / 40m 480p Series`) → live time & disk estimates.

### 3-Phase Batch-by-Stage GPU Pipeline & Hybrid Shot Engine
- **Zero VRAM Thrashing:** Episodes execute in 3 clean phases:
  1. **Phase 1 (Audio & Prompts):** Synthesize all scene voices (auto-extending shot duration cleanly if spoken audio runs longer than planned) and translate visual prompts in a single LLM pass.
  2. **Phase 2 (Hot-VRAM Keyframes):** Generate all keyframes back-to-back while FLUX.2 stays warm in VRAM — automatically skipping end-frame generation on `camera` and `dialogue` shots to cut keyframe time nearly in half.
  3. **Phase 3 (Engine-Grouped Clips):** Group clip rendering by backend (`still-motion → lipsync → ltxv-distilled → freevideo-h3`) while preserving exact scene timeline order, unloading VRAM cleanly only on engine boundaries.
- **Per-Shot Hybrid Engine & Scene-Block Expander:** Assign `auto`, `dialogue` (external lip-sync CLI), `action` (LTX-Video 480p), `camera` (8-direction zero-VRAM FFmpeg cinema motion), or `hero` (MiniMax H3) per shot, and expand dramatic beats into 4–12 continuous 5s shots via `POST /api/studio/projects/{id}/expand-block` (up to 45 min / 600 shots per episode).

### Visual Consistency & Multi-Speaker Studio Audio
- **Reusable Ingredients (Characters, Locations & Props):** Generate or upload reference sheets once and link them across episodes. ShortsFlow passes references directly into diffusion conditioning (`ReferenceLatent` / `FreeVideo` references) for visual continuity.
- **Dual Local TTS Engines (Per-Character Voices):** Assign a unique voice to every character using either **Kokoro-82M (Apache-2.0)** *(11 natural studio voices across EN/FR/ES/IT/PT, zero VRAM, 1-click download in Assets)* or external **Piper TTS CLI** *(Turkish, English, German, French, Spanish, Russian, and more)*.
- **Automatic English Prompt Translation:** Write briefs, scripts, and dialogue in Turkish (or other languages) — ShortsFlow transparently translates visual & motion prompts into clean English for diffusion models while keeping voiceover and subtitles in your target language.

### Editing, Delivery & Resilience
- **1-to-1 Voice-Synced Subtitles (or Subtitle-Free Cinema):** Captions split dynamically at natural punctuation boundaries, match exact spoken WAV durations, and burn into the lower safe zone (`yuv420p` H.264), or disable captions completely (`caption_style: "none"`) for pure dialogue films.
- **Royalty-Free Synthesized BGM + Auto-Ducking:** Built-in ambient music presets (or custom MP3/WAV uploads) mixed with FFmpeg sidechain compression so music ducks smoothly underneath speech.
- **Stale Asset Detection & Alternate Takes:** Content hashing flags when edited dialogue or prompts outdate existing audio/frames; every regeneration keeps prior takes selectable inside the scene editor.
- **Persistent SSE Queue & System Telemetry:** Bottom-right live queue with ETA estimates, priority bump, cancel/retry, humanized error recovery, 1-click local service launch, and live GPU VRAM / RAM / Disk monitoring.

---

## Architecture

ShortsFlow is a lightweight, self-contained **FastAPI + React** application that orchestrates external local AI engines strictly out-of-process — keeping the core codebase clean, modular, and **100% Apache-2.0**.

```mermaid
flowchart LR
    UI["React 18 + Vite UI<br/>(Router, Storyboard, SSE Queue)"] <-->|REST + SSE| API["FastAPI Server<br/>(studio.app / routes)"]
    API <--> DB[("SQLite WAL<br/>Documents, Revisions & Job Queue")]
    DB <--> Worker["Detached GPU Worker<br/>(studio.worker / 3-Phase Pipeline)"]

    Worker -->|OpenAI-compat HTTP| Ollama["Ollama / Local LLM<br/>(Scripts, Cast, Translation, Publish Pack)"]
    Worker -->|HTTP API| Comfy["ComfyUI (aimdo Dynamic VRAM)<br/>(FLUX.2 4B, Qwen-Image, LTX-Video)"]
    Worker -->|CLI Subprocess| FV["FreeVideo Engine<br/>(MiniMax H3 + Step Cache)"]
    Worker -->|CLI / Warm HTTP| Lip["External Lip-Sync (Optional)<br/>(Ditto / MuseTalk / LivePortrait)"]
    Worker -->|CPU Subprocess| TTS["Kokoro-82M & Piper CLI<br/>(Multi-Character Studio Voices)"]
    Worker -->|CLI Subprocess| FFmpeg["FFmpeg<br/>(Camera Motion, Xfade, Subtitles, Auto-Ducking)"]
```

---

## Hardware & Quality Profiles

ShortsFlow is **Bring Your Own Models (BYOM)** — no model weights are bundled in this repository. It is engineered and tested on consumer GPUs with **8 GB VRAM and 16 GB system RAM** (benchmarked on **NVIDIA GeForce RTX 5060**), automatically releasing VRAM between LLM, image, lip-sync, and video stages.

| Quality Profile | Image Model | Video Model | Est. Speed *(8 GB VRAM)* | Best For |
|---|---|---|---|---|
| **Balanced *(Recommended)*** | FLUX.2 `[klein]` 4B FP8 | MiniMax H3 INT8 *(FreeVideo + `easycache-av`)* | ~3–3.5 min / scene | **Stylized episodic shorts** *(clay, 2D, noir, anime)* with strong motion |
| **Fast (Draft)** | FLUX.2 `[klein]` 4B FP8 | LTX-Video 0.9.8 2B Distilled FP8 | ~1–1.5 min / scene | Rapid iteration, storyboarding & stylized motion |
| **High (Cinematic)** | Qwen-Image-2.1 Turbo INT8 | MiniMax H3 INT8 *(FreeVideo + step-cache)* | ~12 min / scene | Maximum detail hero shots |
| **Still Motion** | Any image model | FFmpeg directional cinema motion *(8 camera moves)* | ~10–25 sec / scene | Explainers, faceless documentaries & establishing shots |
| **Hybrid Long-Form (480p)** | FLUX.2 `[klein]` 4B FP8 *(1 frame on dialogue/camera)* | Per-shot: `dialogue` (Lip-Sync CLI) + `action` (LTX-Video 480p) + `camera` (FFmpeg) + `hero` (H3) | ~2–3 hrs / 30-min ep *(warm lip-sync server)* | Experimental long-form multi-scene workflows |

> [!TIP]
> **Honest 8 GB VRAM Reality Check:**
> - **Where 8 GB local GPUs genuinely shine today:** **30–90 second stylized shorts** (clay stop-motion, 2D animation, noir comic, sci-fi/history explainers) and **faceless atmospheric documentaries**. Stylized art hides micro-artifacts and pairs cleanly with FLUX.2 4B + MiniMax H3.
> - **Where 8 GB local GPUs hit current model limits:** **30-minute photorealistic multi-actor live-action drama.** While ShortsFlow's hybrid 480p pipeline supports it end-to-end, 2B–4B local models and single-image lip-sync still show uncanny-valley stiffness on realistic human acting compared to 24–80 GB server models or cloud video APIs.

---

## Quick Start

### 1. Prerequisites

| Requirement | Notes |
|---|---|
| **Python 3.11+** | Backend API & detached GPU worker |
| **Node.js 18+** | Frontend build (Vite + React 18) |
| **FFmpeg & FFprobe** | Must be available on system `PATH` |
| **[Ollama](https://ollama.com/)** | Local LLM server (e.g. `ollama pull qwen3-vl:8b-instruct`) |
| **[ComfyUI](https://github.com/comfyanonymous/ComfyUI)** | Local image & LTX-Video server (`http://127.0.0.1:8188`). On Windows 8 GB GPUs, keep ComfyUI's native `comfy-aimdo` dynamic VRAM enabled (`--disable-pinned-memory --disable-all-custom-nodes`; avoid `--disable-dynamic-vram`). |
| **Kokoro-82M** *(optional)* | 1-click download directly inside ShortsFlow's **Assets** page (Apache-2.0, CPU, zero VRAM) |
| **Piper CLI** *(optional)* | External local TTS executable (`STUDIO_PIPER_BIN` or on `PATH`) |
| **[FreeVideo](https://github.com/FlashML-org/FreeVideo)** *(optional)* | Local MiniMax H3 video generation engine |
| **External Lip-Sync CLI** *(optional)* | Out-of-process wrapper for **Ditto TalkingHead** (Apache-2.0), **MuseTalk**, or **LivePortrait** via `STUDIO_LIPSYNC_CMD` |

### 2. Clone & Configure Backend

```bash
git clone https://github.com/DenizEryilmaz/ShortsFlow.git
cd ShortsFlow

python -m venv .venv

# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` to match your local installations:

| Variable | Default | Description |
|---|---|---|
| `STUDIO_HOST` | `127.0.0.1` | Bind host for FastAPI server |
| `STUDIO_PORT` | `8010` | Port for Web UI and API |
| `STUDIO_DATA_DIR` | `./data` | Directory for SQLite DB, uploaded assets, caches, and rendered jobs |
| `STUDIO_LLM_BASE_URL` | `http://127.0.0.1:11434/v1` | OpenAI-compatible local LLM endpoint |
| `STUDIO_LLM_MODEL` | `qwen3-vl:8b-instruct` | Default LLM for scriptwriting, translation, cast & publish packs |
| `STUDIO_COMFY_URL` | `http://127.0.0.1:8188` | Running ComfyUI server URL |
| `STUDIO_COMFY_ROOT` | `../ComfyUI-local` | Path to local ComfyUI folder (for model discovery & 1-click start) |
| `STUDIO_FREEVIDEO_ROOT` | `../FreeVideo-local` | Optional path to local FreeVideo installation |
| `STUDIO_FREEVIDEO_STEP_CACHE` | `easycache-av` | FreeVideo step cache mode (`easycache-av`, `fbcache`, or `none`) |
| `STUDIO_FREEVIDEO_BASE_STEPS` | `6` | Base denoising steps for FreeVideo H3 (`4..16`) |
| `STUDIO_PIPER_BIN` | `piper` | Optional path to external Piper TTS CLI executable |
| `STUDIO_LIPSYNC_CMD` | *(empty)* | Optional external lip-sync CLI template with `{image} {audio} {output} {width} {height} {duration}` placeholders; gracefully falls back to subtle portrait motion when unset or when no face is detected |
| `STUDIO_LIPSYNC_URL` | `http://127.0.0.1:8192` | Optional warm-memory lip-sync HTTP server URL; ShortsFlow calls `POST /unload` before ComfyUI/FreeVideo to free VRAM cleanly |
| `STUDIO_SCHEDULER_POLICY` | `stage_batching` | Real **[GPUFlow](https://github.com/DenizEryilmaz/GPUFlow) v0.2.0** scheduler policy (`stage_batching`, `sequential`, or `resource_aware`) driving episode renders |

### 3. Build Frontend & Launch (or Try GPU-Free Demo Mode!)

**Option A — Instant GPU-Free Demo Mode (No Ollama, ComfyUI, or GPU required):**
```bash
# Via Docker Compose:
docker compose --profile demo up --build

# Or directly in Python (with FFmpeg installed):
STUDIO_DEMO_MODE=1 python -m studio.app
```

**Option B — Full Local GPU Studio:**
```bash
cd frontend
npm install
npm run build
cd ..

python -m studio.app
```

Open **[http://127.0.0.1:8010](http://127.0.0.1:8010)** in your browser.

### 4. Development Mode, Tests & Comparative Benchmarks

```bash
# Run backend test suite (43 unit, P0 correctness, GPUFlow integration & GPU-free E2E tests)
pytest -v

# Run reproducible stateful-VRAM mock scheduler benchmark (sequential vs stage_batching vs resource_aware)
python benchmarks/run.py

# Run frontend with Vite hot reload (proxies /api to :8010)
cd frontend && npm run dev
```

See **[benchmarks/reports/scheduler-comparison.md](./benchmarks/reports/scheduler-comparison.md)** for full stateful-VRAM mock benchmark results *(300-task hybrid workload: 150 loads / 149 GPU model switches under `sequential` → **3 loads / 2 switches** under `stage_batching` / `resource_aware`; W3 single-scene edit achieves **16/18** stage checkpoint hits via automatic `parent_result_digests` invalidation)*. Additional technical docs: [Architecture](./docs/architecture.md) · [Security Model](./docs/security.md) · [Baseline Record](./docs/baseline.md).

---

## API Highlights

ShortsFlow exposes a clean REST + SSE API under `/api/studio` for scripting, batch series generation, and custom automation:

| Endpoint | Purpose |
|---|---|
| `GET /api/studio/library` | List all Series, Episodes, Characters/Locations, and Templates |
| `POST /api/studio/series/{id}/episodes` | Create a new episode inheriting the Series Bible (style, cast, voices, format) |
| `POST /api/studio/projects/{id}/expand-block` | Expand a 15–30s dramatic beat into 4–12 continuous 5s hybrid shots via LLM |
| `POST /api/studio/projects/{id}/jobs` | Queue `script`, `render`, `full`, or single-scene (`scene_audio`, `scene_first`, `scene_clip`) jobs |
| `GET /api/studio/estimate` | Calculate hybrid or standard ETA & disk usage for any episode/shot count |
| `GET /api/studio/events/stream` | Real-time Server-Sent Events stream for queue progress and worker logs |
| `GET /api/studio/jobs/{id}/export.zip` | Download full delivery bundle (`final.mp4`, `captions.srt`, `stages.json`, per-scene clips) |
| `GET /api/studio/system/status` | Live health probe for ComfyUI, Ollama, Worker, FFmpeg, GPU VRAM, RAM & Disk |
| `GET /api/studio/metrics` | Prometheus-compatible job & runtime telemetry metrics (zero sensitive labels) |

---

## Project Structure

```text
ShortsFlow/
├── studio/                     # FastAPI backend & local GPU production pipeline
│   ├── app.py                  # Standalone FastAPI entrypoint & SPA static serving
│   ├── routes.py               # REST API + SSE (/api/studio/events/stream)
│   ├── schema.py               # Pydantic v2 models (Series, Project, Scene, Character)
│   ├── store.py                # SQLite WAL store, CAS finalizer, crash-loop guard & queue
│   ├── worker.py               # Detached background GPU job runner
│   ├── orchestrator.py         # Real GPUFlow v0.2.0 TaskGraph builder & ShortsFlow engine adapter
│   ├── metrics.py              # ShortsFlow SQLite + GPUFlow Prometheus metrics exporter
│   ├── pipeline.py             # GPUFlow-backed episode pipeline, hybrid shots, subtitles, BGM & FFmpeg render
│   ├── providers.py            # ComfyUI, FreeVideo, Lip-Sync CLI, FFmpeg & VRAM lifecycle adapters
│   ├── llm.py                  # OpenAI-compatible structured JSON LLM client
│   ├── media.py                # Out-of-process Kokoro-82M / Piper TTS, BGM synth & 10 style presets
│   ├── models.py               # Installed engine/model discovery & voice registry
│   ├── style_examples.py       # 10 curated visual styles + 20s TR/EN demo generator
│   └── system_info.py          # Service health, GPU/RAM/Disk telemetry & cache tools
├── frontend/                   # React 18 + React Router + Vite Studio UI
│   └── src/
│       ├── components/         # AppShell, QueueDrawer, DeliveryTheater, UI Primitives
│       ├── context/            # StudioContext (state, SSE stream, notifications)
│       ├── pages/              # Home, SeriesList, SeriesHub, EpisodeWorkspace,
│       │                       # Wizard, Library, Assets, System
│       └── styles/studio.css   # Unified dark-studio design system
├── tests/                      # Automated backend test suite (43 pytest tests)
├── docs/screenshots/           # README preview screenshots
├── .env.example                # Environment configuration template
├── requirements.txt            # Core Apache/MIT/BSD Python dependencies
└── LICENSE                     # Apache License 2.0
```

---

## Third-Party Engine & Model Licenses

ShortsFlow itself is licensed under the **Apache License 2.0** ([LICENSE](./LICENSE)).  
This repository **does not include or redistribute** any third-party engines, AI model weights, or voice checkpoints. When you download and run external engines or models locally, **you are solely responsible for complying with their respective licenses**:

| Component | Integration Mode | License | Key Terms & Notes |
|---|---|---|---|
| **ShortsFlow** *(this repo)* | Core codebase | **Apache-2.0** | Permissive open source |
| **Ollama** | External HTTP API | MIT | Separate local server |
| **ComfyUI** | External HTTP API | GPL-3.0 | Separate local server |
| **FreeVideo** *(engine code)* | External CLI subprocess | Apache-2.0 | Separate local installation |
| **FFmpeg** | External CLI subprocess | LGPL / GPL | System binary |
| **Kokoro-82M** (`kokoro-onnx`) | External CPU subprocess *(optional)* | **Apache-2.0** *(weights)* / MIT *(wrapper)* | 11 natural studio voices (EN/FR/ES/IT/PT), zero VRAM, 1-click download in Assets |
| **Piper TTS** | External CLI subprocess | GPL-3.0-or-later | Invoked strictly out-of-process via CLI (`STUDIO_PIPER_BIN`) |
| **Ditto TalkingHead** | External CLI / HTTP *(optional)* | **Apache-2.0** | Single-image audio-driven head/eye/lip animation via `STUDIO_LIPSYNC_CMD` |
| **Other Lip-Sync CLIs** *(MuseTalk / LivePortrait)* | External CLI subprocess *(optional)* | Upstream license *(e.g. MIT)* | Invoked strictly out-of-process via `STUDIO_LIPSYNC_CMD`; no weights bundled |
| **Qwen3-VL-8B-Instruct** | Model weights *(user-supplied)* | **Apache-2.0** | Commercial & open-source friendly |
| **FLUX.2 `[klein]` 4B** | Model weights *(user-supplied)* | **Apache-2.0** | Commercial & open-source friendly *(9B / dev variants are non-commercial)* |
| **LTX-Video 0.9.8** | Model weights *(user-supplied)* | LTX Open Weights / Community | Commercial free under revenue cap; review Lightricks terms |
| **MiniMax H3** | Model weights *(user-supplied)* | MiniMax H3 Community License | Revenue cap, UI attribution, and territorial restrictions (US/EU/UK/KR) — review MiniMax terms before commercial use |
| **Qwen-Image-2.1** | Model weights *(user-supplied)* | Qwen Research License | **Non-commercial** research/evaluation license for weights |
| **Piper Voices** (`rhasspy/piper-voices`) | Voice checkpoints *(user-downloaded)* | Per-voice `MODEL_CARD` | Licenses vary per voice dataset (CC0, CC-BY, research-only); inspect each voice's `MODEL_CARD` on Hugging Face |

---

## Roadmap

- [x] Additional open-source TTS backend (**Kokoro-82M** Apache-2.0 studio voices)
- [x] 3-phase batch-by-stage GPU pipeline & hybrid per-shot engine (`dialogue / action / camera / hero`)
- [x] External lip-sync CLI & warm-server VRAM handoff (`Ditto / MuseTalk / LivePortrait`)
- [x] Subtitle-free cinema mode (`caption_style: "none"`) & automatic shot-duration expansion
- [x] Real **[GPUFlow v0.2.0](https://github.com/DenizEryilmaz/GPUFlow)** DAG orchestration & GPU-free Docker Compose Demo profile (`docker compose --profile demo up --build`)
- [ ] Full English / Turkish UI locale switcher (currently UI defaults to Turkish with multilingual content output)
- [ ] Optional cloud video API adapters (for users who want photorealistic long-form drama beyond 8 GB local VRAM)
- [ ] Optional NVIDIA GPU passthrough profile in Docker Compose for Linux GPU hosts
- [ ] Scene-level timeline waveform scrubbing & custom subtitle font/position controls

---

## Contributing

Contributions, bug reports, and feature ideas are warmly welcome!

1. Fork the repository and create a feature branch (`git checkout -b feat/my-feature`).
2. Run tests (`pytest -v`) and verify the frontend build (`cd frontend && npm run build`).
3. Open a Pull Request describing your changes clearly.

---

## License

Copyright © 2026 **Deniz Eryilmaz**.  
Licensed under the **Apache License, Version 2.0** — see the [LICENSE](./LICENSE) file for full details.
