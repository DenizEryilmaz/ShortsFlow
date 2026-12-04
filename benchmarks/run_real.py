"""Measure the actual ShortsFlow render path on a dedicated local ComfyUI server."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

POLICIES = ("stage_batching", "sequential", "resource_aware")
SAMPLE_INTERVAL_SEC = 1.0


def gpu_sample() -> dict[str, str | int]:
    output = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader,nounits", "-i", "0"],
        text=True,
        timeout=5,
    )
    name, total, used = map(str.strip, output.strip().split(","))
    return {"gpu": name, "total_mib": int(total), "used_mib": int(used)}


def run_policy(root: Path, policy: str, repeat: int, video_engine: str) -> dict:
    from gpuflow import __version__, file_sha256
    from studio import pipeline, providers
    from studio.schema import Project, Scene, Script, Settings
    from studio.store import Store

    os.environ["STUDIO_SCHEDULER_POLICY"] = policy
    store = Store(root / f"{policy}-{repeat}")
    project = Project(
        name="Lantern benchmark",
        settings=Settings(
            image="flux2-klein-4b", video=video_engine, voice="en_US-lessac-medium",
            renderer="ffmpeg", language="en", aspect_ratio="1:1", width=256, height=256,
            seed=743, auto_translate_prompts=False,
        ),
        script=Script(title="Lantern benchmark", scenes=[
            Scene(id="workshop", title="Workshop", duration=3, shot_mode="camera", camera_move="push",
                  narration="The lantern wakes.", caption="The lantern wakes.",
                  visual_prompt="A glowing brass lantern on an oak workbench in a warm illustrated workshop"),
            Scene(id="harbor", title="Harbor", duration=3,
                  shot_mode="action" if video_engine == "ltxv-distilled" else "camera", camera_move="pull",
                  narration="Its light reaches the harbor.", caption="Its light reaches the harbor.",
                  visual_prompt="A brass lantern overlooking a calm harbor at night, illustrated storybook scene",
                  motion_prompt="Soft ripples move across the harbor as the camera slowly pulls back"),
        ]),
    )
    snapshot = {"project": project.model_dump(), "characters": [], "models": []}
    job_id = store.submit("benchmark", "render", snapshot)["id"]
    job = store.claim()
    baseline = gpu_sample()
    samples = [{"elapsed_sec": 0, **baseline}]
    done = threading.Event()
    start = time.monotonic()

    def poll_gpu() -> None:
        while not done.wait(SAMPLE_INTERVAL_SEC):
            try:
                samples.append({"elapsed_sec": round(time.monotonic() - start, 3), **gpu_sample()})
            except (OSError, ValueError, subprocess.SubprocessError):
                samples.append({"elapsed_sec": round(time.monotonic() - start, 3), "used_mib": None})

    sampler = threading.Thread(target=poll_gpu, daemon=True)
    sampler.start()
    try:
        result = pipeline.execute(store, job)
    finally:
        elapsed = time.monotonic() - start
        done.set()
        sampler.join()
        (store.root / "gpu-samples.json").write_text(json.dumps(samples, indent=2), encoding="utf-8")

    video = store.root / result["video"]
    if not pipeline.validate_media(video) or [row["stem"] for row in result["scenes"]] != ["scene-01", "scene-02"]:
        raise RuntimeError("Benchmark output failed media or timeline validation.")
    usage = [sample["used_mib"] for sample in samples[1:] if sample["used_mib"] is not None]
    return {
        "policy": policy, "repeat": repeat, "mode": "real_gpu", "status": "completed", "job_id": job_id,
        "gpuflow_version": __version__, "video_engine": video_engine,
        "gpu": baseline["gpu"], "sample_interval_sec": SAMPLE_INTERVAL_SEC,
        "baseline_used_mib": baseline["used_mib"], "sampled_peak_device_used_mib": max(usage, default=None),
        "wall_sec": round(elapsed, 3), "media_duration_sec": providers.movie_duration(video),
        "video_sha256": file_sha256(video), "scheduler": result["scheduler"],
        "settings": project.settings.model_dump(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New directory for media, telemetry and summary")
    parser.add_argument("--policies", nargs="+", choices=POLICIES, default=POLICIES)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--video-engine", choices=("still-motion", "ltxv-distilled"), default="still-motion")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    if os.getenv("STUDIO_COMFY_MANAGE_MEMORY") != "1":
        parser.error("set STUDIO_COMFY_MANAGE_MEMORY=1 for a dedicated ComfyUI instance")
    os.environ["STUDIO_DEMO_MODE"] = "0"
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)

    from studio import providers

    for repeat in range(1, args.repeats + 1):
        for policy in args.policies:
            print(f"{policy} · repeat {repeat}", flush=True)
            providers.unload_comfy()
            try:
                result = run_policy(root, policy, repeat, args.video_engine)
            except Exception as error:
                result = {"policy": policy, "repeat": repeat, "status": "failed", "error": str(error)}
                print(str(error), file=sys.stderr)
            with (root / "summary.jsonl").open("a", encoding="utf-8") as summary:
                summary.write(json.dumps(result, ensure_ascii=False) + "\n")
            if result.get("status") == "failed":
                return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
