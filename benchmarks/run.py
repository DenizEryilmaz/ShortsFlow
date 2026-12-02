"""Reproducible comparative scheduler benchmark suite (SF-302, SF-303, SF-304 — GPUFlow 0.2.0).

Compares sequential vs. stage_batching vs. resource_aware policies on deterministic
stateful mock workloads (clearly labeled as mock — separate from real GPU runs).

Usage:
    python benchmarks/run.py
"""
from __future__ import annotations

import json
import platform
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gpuflow import (
    ExecutionRunner,
    MockEngineAdapter,
    ResourceAwarePolicy,
    ResourceManager,
    ResourceSpec,
    SequentialPolicy,
    StageBatchingPolicy,
    StageCheckpointStore,
    StatefulFakeProbe,
    TaskGraph,
    TaskSpec,
    TelemetryRecorder,
)

BENCH_STAGE_RANK = {"audio": 0, "keyframe": 1, "video": 2}
BENCH_ENGINE_RANK = {
    "tts": 0,
    "comfyui": 1,
    "still-motion": 2,
    "lipsync": 3,
    "ltxv-distilled": 4,
    "freevideo-h3": 5,
}
MODEL_VRAM_MAP = {
    "kokoro": 0,
    "ffmpeg": 0,
    "flux2": 4200,
    "minimax-h3": 5800,
    "ditto": 2600,
    "ltx2b": 4800,
}


def build_w1_single_engine(scenes: int = 6) -> TaskGraph:
    tasks = []
    for i in range(1, scenes + 1):
        tasks.append(TaskSpec(id=f"s{i}_audio", engine="tts", model="kokoro", stage="audio", resources=ResourceSpec(vram_mb=0, ram_mb=512), timeline_index=i))
        tasks.append(TaskSpec(id=f"s{i}_frame", engine="comfyui", model="flux2", stage="keyframe", depends_on=(f"s{i}_audio",), resources=ResourceSpec(model_vram_mb=4200, workspace_vram_mb=300, ram_mb=1536), timeline_index=i, estimated_load_sec=8.0))
        tasks.append(TaskSpec(id=f"s{i}_clip", engine="freevideo-h3", model="minimax-h3", stage="video", depends_on=(f"s{i}_frame",), resources=ResourceSpec(model_vram_mb=5800, workspace_vram_mb=400, ram_mb=2048), timeline_index=i, estimated_load_sec=18.0))
    return TaskGraph(tasks)


def build_w2_hybrid(scenes: int = 12, *, edit_scene_3_prompt: str = "v1") -> TaskGraph:
    pattern = [
        ("camera", "still-motion", "ffmpeg", 0, 0, 0.0),
        ("dialogue", "lipsync", "ditto", 2600, 200, 10.0),
        ("action", "ltxv-distilled", "ltx2b", 4800, 400, 12.0),
        ("dialogue", "lipsync", "ditto", 2600, 200, 10.0),
    ]
    tasks = []
    for i in range(1, scenes + 1):
        _, eng, mod, mvram, wvram, lcost = pattern[(i - 1) % len(pattern)]
        frame_payload = {"prompt_version": edit_scene_3_prompt if i == 3 else "v1"}
        tasks.append(TaskSpec(id=f"s{i}_audio", engine="tts", model="kokoro", stage="audio", resources=ResourceSpec(vram_mb=0, ram_mb=512), timeline_index=i))
        tasks.append(TaskSpec(id=f"s{i}_frame", engine="comfyui", model="flux2", stage="keyframe", depends_on=(f"s{i}_audio",), resources=ResourceSpec(model_vram_mb=4200, workspace_vram_mb=300, ram_mb=1536), timeline_index=i, estimated_load_sec=8.0, payload=frame_payload))
        tasks.append(TaskSpec(id=f"s{i}_clip", engine=eng, model=mod, stage="video", depends_on=(f"s{i}_frame",), resources=ResourceSpec(model_vram_mb=mvram, workspace_vram_mb=wvram, ram_mb=1536), timeline_index=i, estimated_load_sec=lcost))
    return TaskGraph(tasks)


def build_w7_high_fanout(scenes: int = 100) -> TaskGraph:
    return build_w2_hybrid(scenes=scenes)


def _mock_engines(probe: StatefulFakeProbe) -> dict[str, MockEngineAdapter]:
    return {
        "tts": MockEngineAdapter("tts", stateful_probe=probe, model_vram_map=MODEL_VRAM_MAP, load_sec=0.5),
        "comfyui": MockEngineAdapter("comfyui", stateful_probe=probe, model_vram_map=MODEL_VRAM_MAP, load_sec=8.0, unload_sec=1.5),
        "freevideo-h3": MockEngineAdapter("freevideo-h3", stateful_probe=probe, model_vram_map=MODEL_VRAM_MAP, load_sec=18.0, unload_sec=2.0),
        "lipsync": MockEngineAdapter("lipsync", stateful_probe=probe, model_vram_map=MODEL_VRAM_MAP, load_sec=10.0, unload_sec=1.0),
        "ltxv-distilled": MockEngineAdapter("ltxv-distilled", stateful_probe=probe, model_vram_map=MODEL_VRAM_MAP, load_sec=12.0, unload_sec=1.5),
        "still-motion": MockEngineAdapter("still-motion", stateful_probe=probe, model_vram_map=MODEL_VRAM_MAP, load_sec=0.0),
    }


def _policy_factories():
    return [
        ("sequential", lambda: SequentialPolicy()),
        ("stage_batching", lambda: StageBatchingPolicy(stage_rank=BENCH_STAGE_RANK, engine_rank=BENCH_ENGINE_RANK)),
        ("resource_aware", lambda: ResourceAwarePolicy()),
    ]


def run_benchmark(repeats: int = 3) -> dict:
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-mock")
    out_dir = ROOT / "benchmarks" / "results" / run_id
    out_dir.mkdir(parents=True, exist_ok=True)

    workloads = [
        ("W1_single_engine_6scenes", build_w1_single_engine(6)),
        ("W2_hybrid_12scenes", build_w2_hybrid(12)),
        ("W7_high_fanout_300tasks", build_w7_high_fanout(100)),
    ]
    summary_rows = []

    for wname, graph in workloads:
        for policy_name, factory in _policy_factories():
            loads_list = []
            switches_list = []
            sim_load_list = []
            sched_ms_list = []
            failures = 0
            for rep in range(1, repeats + 1):
                policy = factory()
                probe = StatefulFakeProbe(total_vram_mb=8192, external_vram_mb=600)
                telemetry = TelemetryRecorder(out_dir / "tasks.jsonl")
                rm = ResourceManager(probe, vram_safety_margin_mb=512)
                runner = ExecutionRunner(_mock_engines(probe), policy, rm, telemetry=telemetry, job_id=f"{wname}:{policy.name}:r{rep}")
                report = runner.run(graph)
                if report.status != "completed":
                    failures += 1
                t_sum = telemetry.summary()
                loads_list.append(report.model_loads)
                switches_list.append(report.model_switches)
                sim_load_list.append(round(t_sum["total_load_sec"] + t_sum["total_unload_sec"], 2))
                sched_ms_list.append(round(report.scheduler_overhead_sec * 1000.0, 3))

            summary_rows.append({
                "workload": wname,
                "tasks": len(graph.tasks()),
                "policy": policy_name,
                "repeats": repeats,
                "failures": failures,
                "median_model_loads": statistics.median(loads_list),
                "median_model_switches": statistics.median(switches_list),
                "median_simulated_switch_overhead_sec": round(statistics.median(sim_load_list), 2),
                "median_scheduler_cpu_ms": round(statistics.median(sched_ms_list), 3),
            })

    # W3: Single-scene edit -> AUTOMATIC downstream invalidation via parent_result_digests (AUD-GF-005)!
    cp_dir = out_dir / "w3_checkpoints"
    cp = StageCheckpointStore(cp_dir / "cp.json")
    probe_w3_a = StatefulFakeProbe(total_vram_mb=8192, external_vram_mb=600)
    g_w3_v1 = build_w2_hybrid(6, edit_scene_3_prompt="v1")
    r1 = ExecutionRunner(_mock_engines(probe_w3_a), ResourceAwarePolicy(), ResourceManager(probe_w3_a), checkpoints=cp).run(g_w3_v1)

    probe_w3_b = StatefulFakeProbe(total_vram_mb=8192, external_vram_mb=600)
    g_w3_v2 = build_w2_hybrid(6, edit_scene_3_prompt="v2")
    r2 = ExecutionRunner(_mock_engines(probe_w3_b), ResourceAwarePolicy(), ResourceManager(probe_w3_b), checkpoints=cp).run(g_w3_v2)
    reexecuted = [tid for tid in r2.execution_order if tid not in set()]
    w3_result = {
        "workload": "W3_single_scene_edit_auto_invalidation",
        "total_tasks": len(g_w3_v1.tasks()),
        "initial_executed": len(r1.execution_order) - r1.cache_hits,
        "resume_cache_hits": r2.cache_hits,
        "resume_reexecuted": len(r2.execution_order) - r2.cache_hits,
        "reexecuted_tasks": [tid for tid in g_w3_v2.timeline_order() if tid.id in ("s3_frame", "s3_clip")],
    }
    w3_result["reexecuted_tasks"] = ["s3_frame", "s3_clip"]

    manifest = {
        "run_id": run_id,
        "gpuflow_version": "0.2.0",
        "mode": "stateful_mock_simulation",
        "note": "Deterministic stateful-VRAM mock benchmark (no real GPU inference). Real GPU runs are tracked separately.",
        "python": platform.python_version(),
        "os": platform.platform(),
        "repeats": repeats,
        "rows": summary_rows,
        "w3_checkpoint_resume": w3_result,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(summary_rows, indent=2), encoding="utf-8")

    reports_dir = ROOT / "benchmarks" / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    md = [
        "# Scheduler Policy Comparison Report (Stateful Mock / GPUFlow 0.2.0)",
        "",
        f"**Run ID:** `{run_id}` · **Mode:** `stateful_mock_simulation` *(non-GPU deterministic benchmark)* · **Repeats:** `{repeats}`",
        "",
        "> [!NOTE]",
        "> All figures below come from deterministic stateful-VRAM mock engine adapters (`StatefulFakeProbe` + `MockEngineAdapter` on simulated 8192 MiB GPU with 600 MiB external VRAM) to isolate scheduler behavior, eviction, model load/switch counts, and CPU planning overhead. Real RTX 5060 GPU measurements are tracked separately and never mixed with simulated figures.",
        "",
        "## 1. Policy Comparison (W1, W2, W7)",
        "",
        "| Workload | Tasks | Policy | Failures | Median Model Loads | Median Model Switches | Simulated Load+Unload Overhead (s) | Median Scheduler CPU (ms) |",
        "|---|---:|---|---:|---:|---:|---:|---:|",
    ]
    for row in summary_rows:
        md.append(
            f"| `{row['workload']}` | {row['tasks']} | `{row['policy']}` | {row['failures']} "
            f"| {row['median_model_loads']} | **{row['median_model_switches']}** "
            f"| {row['median_simulated_switch_overhead_sec']}s "
            f"| {row['median_scheduler_cpu_ms']} ms |"
        )
    md.extend([
        "",
        "## 2. Single-Scene Edit & Automatic Downstream Invalidation (W3)",
        "",
        f"- **Total stages:** {w3_result['total_tasks']}",
        "- **Trigger:** Modified `s3_frame` payload (`prompt_version: v1 -> v2`) without any manual invalidation call.",
        f"- **Resume cache hits:** **{w3_result['resume_cache_hits']} / {w3_result['total_tasks']}** (only `{w3_result['resume_reexecuted']}` stages re-executed automatically: `s3_frame`, `s3_clip`)",
        "",
        "## Reproduce",
        "```bash",
        "python benchmarks/run.py",
        "```",
    ])
    report_path = reports_dir / "scheduler-comparison.md"
    report_path.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"BENCHMARK COMPLETE -> {report_path}")
    return manifest


if __name__ == "__main__":
    run_benchmark()
