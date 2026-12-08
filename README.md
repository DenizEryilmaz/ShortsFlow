# ShortsFlow

**Make animated shorts and episodic videos on your own machine.**

Plan scenes in a visual storyboard, reuse characters across episodes, and render narration, captions, and clips into a finished video.

[![CI](https://github.com/DenizEryilmaz/ShortsFlow/actions/workflows/ci.yml/badge.svg)](https://github.com/DenizEryilmaz/ShortsFlow/actions/workflows/ci.yml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-555)](./LICENSE)

[Try the GPU-free demo](#try-the-demo) · [Set up local models](#run-with-local-models) · [See measured results](#performance) · [Türkçe](#türkçe)

![ShortsFlow episode storyboard with scene thumbnails, narration playback, and editable shot settings](./docs/screenshots/episode-storyboard.png)

## Try the demo

With Docker and Compose installed, run:

```bash
git clone https://github.com/DenizEryilmaz/ShortsFlow.git
cd ShortsFlow
docker compose --profile demo up --build
```

Open [localhost:8010](http://127.0.0.1:8010), find **The Clockwork Lantern**, and queue a render for **The Lantern Awakes**. Open the finished video in the library. Demo mode uses built-in sample providers and runs without a GPU, model weights, or external inference services.

## From brief to export

1. **Plan.** Organize a series into episodes and scenes. Reuse cast, locations, voices, and style settings across episodes.
2. **Storyboard.** Edit each scene’s narration and prompts. Review its audio, keyframes, and clip. Regenerate individual stages or select a previous take.
3. **Render.** Choose CPU camera motion, LTX-Video action, dialogue lip sync, or a FreeVideo hero shot as your local engines allow. The worker batches ready tasks by stage and assembles them in scene order.
4. **Deliver.** Preview the episode and export MP4, SRT captions, or a ZIP with production assets. Adjust background music, caption style, and aspect ratio for delivery.

[Series Hub preview](./docs/screenshots/series-hub.png) · [Delivery Theater preview](./docs/screenshots/delivery-theater.png)

## Run with local models

Use Python 3.11, Node.js 20 or newer, Git, and a version of FFmpeg that provides both `ffmpeg` and `ffprobe` on your PATH. Clone the repository as shown above, then run the commands for your shell from its root.

<details>
<summary>Windows PowerShell</summary>

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
npm --prefix frontend ci
npm --prefix frontend run build
```

Edit `.env`, start your model services, then launch:

```powershell
.\.venv\Scripts\python.exe -m studio.app
```

</details>

<details>
<summary>Bash</summary>

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
npm --prefix frontend ci
npm --prefix frontend run build
```

Edit `.env`, start your model services, then launch:

```bash
.venv/bin/python -m studio.app
```

</details>

Configure a local OpenAI-compatible service such as Ollama for scripts and prompt translation. Point ShortsFlow at ComfyUI for FLUX.2, Qwen-Image, or LTX-Video, and set up a local Piper or Kokoro voice for narration. Add FreeVideo or a lip-sync CLI when your shots need them. [Configuration example](./.env.example) · [Ollama](https://ollama.com/) · [ComfyUI](https://github.com/Comfy-Org/ComfyUI) · [FreeVideo](https://github.com/FlashML-org/FreeVideo)

Open [localhost:8010](http://127.0.0.1:8010). The [System status page](http://127.0.0.1:8010/system) shows service and hardware checks. See the [local deployment boundaries](./docs/security.md) before exposing the app beyond loopback.

## Performance

| RTX 5060 workload | Generated size | Observed result |
| --- | ---: | --- |
| Two FLUX.2 scenes with CPU camera motion | 256 × 256 | 41.1–52.1 s end to end across six runs. |
| Two scenes, one with LTX-Video | 256 × 256 | 73.8 s end to end, 7,395 MiB sampled peak device VRAM. |
| Four scenes, two with LTX-Video | 832 × 480 | A **20.07 s** narrated **1080p export**, with 145.42 s of GPUFlow scheduler time and 7,543 MiB sampled peak device VRAM. |

The four-scene run used 832 × 480 generation and FFmpeg scaled the delivery to 1080p. GPUFlow scheduler time excludes final assembly and export. [Two-scene results](./benchmarks/reports/rtx-5060-smoke.md) · [Four-scene results and reproduction](./benchmarks/reports/rtx-5060-extended.md)

Run the [scheduler simulation](./benchmarks/reports/scheduler-comparison.md) to compare batching, model switches, and checkpoint reuse under deterministic workloads.

## Architecture and development

React and FastAPI share a SQLite-backed job queue with a detached worker. [GPUFlow](https://github.com/DenizEryilmaz/GPUFlow) schedules the worker’s scene tasks and restores verified stage results across retries. FFmpeg handles media assembly and export. See the [architecture guide](./docs/architecture.md) for the data flow.

Run backend tests and the production frontend build from the repository root with your virtual environment active:

```bash
python -m pytest -q
npm --prefix frontend ci
npm --prefix frontend run build
```

With the app running, open the [interactive API reference](http://127.0.0.1:8010/docs). Queue events stream from `/api/studio/events/stream` and Prometheus metrics are available at `/api/studio/metrics`.

## Türkçe

**ShortsFlow**, bölümlü animasyon ve kısa video üretimi için yerel bir stüdyodur. Sahneleri storyboard’da düzenleyebilir, ses ve görüntüleri ayrı ayrı üretebilir, videoyu altyazıyla dışa aktarabilirsiniz. Docker ile [demo modunu](#try-the-demo) açıp **The Clockwork Lantern** örneğini GPU veya model kurulumu olmadan deneyebilirsiniz. Kendi modellerinizi kullanmak için [yerel kurulum](#run-with-local-models) bölümüne bakın.

## License

ShortsFlow is licensed under [Apache 2.0](./LICENSE). External engines, model weights, and voice files are installed separately. Check the upstream terms for the components and checkpoints you use.
