"""Reproducible comparative scheduler benchmark suite (SF-302, SF-303, SF-304).

Compares sequential vs. stage_batching vs. resource_aware policies on deterministic
mock/simulated workloads (clearly labeled as mock — separate from real GPU runs).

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

from studio.runtime import (
    ExecutionRunner,
    MockEngineAdapter,
    MockResourceProbe,
    ResourceAwarePolicy,
    ResourceManager,
    ResourceSpec,
    SequentialPolicy,
    StageBatchingPolicy,
    StageCheckpointStore,
    TaskGraph,
    TaskSpec,
    TelemetryRecorder,
)


def build_w1_single_engine(scenes: int = 6) -> TaskGraph:
    tasks = []
    for i in range(1, scenes + 1):
        tasks.append(TaskSpec(id=f"s{i}_audio", engine="tts", model="kokoro", stage="audio", resources=ResourceSpec(0, 512), timeline_index=i))
        tasks.append(TaskSpec(id=f"s{i}_frame", engine="comfyui", model="flux2", stage="keyframe", depends_on=(f"s{i}_audio",), resources=ResourceSpec(4500, 2048), timeline_index=i, estimated_load_sec=8.0))
        tasks.append(TaskSpec(id=f"s{i}_clip", engine="freevideo-h3", model="minimax-h3", stage="video", depends_on=(f"s{i}_frame",), resources=ResourceSpec(6200, 3600), timeline_index=i, estimated_load_sec=18.0))
    return TaskGraph(tasks)


def build_w2_hybrid(scenes: int = 12) -> TaskGraph:
    pattern = [("camera", "still-motion", "ffmpeg", 0, 0.0), ("dialogue", "lipsync", "ditto", 2800, 10.0), ("action", "ltxv-distilled", "ltx2b", 5200, 12.0), ("dialogue", "lipsync", "ditto", 2800, 10.0)]
    tasks = []
    for i in range(1, scenes + 1):
        _, eng, mod, vram, lcost = pattern[(i - 1) % len(pattern)]
        tasks.append(TaskSpec(id=f"s{i}_audio", engine="tts", model="kokoro", stage="audio", resources=ResourceSpec(0, 512), timeline_index=i))
        tasks.append(TaskSpec(id=f"s{i}_frame", engine="comfyui", model="flux2", stage="keyframe", depends_on=(f"s{i}_audio",), resources=ResourceSpec(4500, 2048), timeline_index=i, estimated_load_sec=8.0))
        tasks.append(TaskSpec(id=f"s{i}_clip", engine=eng, model=mod, stage="video", depends_on=(f"s{i}_frame",), resources=ResourceSpec(vram, 2048), timeline_index=i, estimated_load_sec=lcost))
    return TaskGraph(tasks)


def build_w7_high_fanout(scenes: int = 100) -> TaskGraph:
    return build_w2_hybrid(scenes=scenes)


def _mock_engines() -> dict[str, MockEngineAdapter]:
    return {
        "tts": MockEngineAdapter("tts", load_sec=0.5),
        "comfyui": MockEngineAdapter("comfyui", load_sec=8.0, unload_sec=1.5),
        "freevideo-h3": MockEngineAdapter("freevideo-h3", load_sec=18.0, unload_sec=2.0),
        "lipsync": MockEngineAdapter("lipsync", load_sec=10.0, unload_sec=1.0),
        "ltxv-distilled": MockEngineAdapter("ltxv-distilled", load_sec=12.0, unload_sec=1.5),
        "still-motion": MockEngineAdapter("still-motion", load_sec=0.0),
    }


def run_benchmark(repeats: int = 3) -> dict:
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-mock")
    out_dir = ROOT / "benchmarks" / "results" / run_id
    out_dir.mkdir(parents=True, exist_ok=True)

    workloads = [
        ("W1_single_engine_6scenes", build_w1_single_engine(6)),
        ("W2_hybrid_12scenes", build_w2_hybrid(12)),
        ("W7_high_fanout_300tasks", build_w7_high_fanout(100)),
    ]
    policies = [SequentialPolicy, StageBatchingPolicy, ResourceAwarePolicy]
    summary_rows = []

    for wname, graph in workloads:
        for policy_cls in policies:
            switches_list = []
            sim_load_list = []
            sched_ms_list = []
            failures = 0
            for rep in range(1, repeats + 1):
                policy = policy_cls()
                telemetry = TelemetryRecorder(out_dir / "tasks.jsonl")
                rm = ResourceManager(MockResourceProbe(total_vram_mb=8192, free_vram_mb=7200))
                runner = ExecutionRunner(_mock_engines(), policy, rm, telemetry=telemetry, job_id=f"{wname}:{policy.name}:r{rep}")
                report = runner.run(graph)
                if report.status != "completed":
                    failures += 1
                t_sum = telemetry.summary()
                switches_list.append(report.model_switches)
                sim_load_list.append(round(t_sum["total_load_sec"] + t_sum["total_unload_sec"], 2))
                sched_ms_list.append(round(report.scheduler_overhead_sec * 1000.0, 3))

            summary_rows.append({
                "workload": wname,
                "tasks": len(graph.tasks()),
                "policy": policy_cls.name,
                "repeats": repeats,
                "failures": failures,
                "median_model_switches": statistics.median(switches_list),
                "median_simulated_switch_overhead_sec": round(statistics.median(sim_load_list), 2),
                "median_scheduler_cpu_ms": round(statistics.median(sched_ms_list), 3),
            })

    # W3: Single-scene edit + checkpoint resume comparison
    cp_dir = out_dir / "w3_checkpoints"
    cp = StageCheckpointStore(cp_dir / "cp.json")
    g_w3 = build_w2_hybrid(6)
    r1 = ExecutionRunner(_mock_engines(), ResourceAwarePolicy(), ResourceManager(), checkpoints=cp).run(g_w3)
    invalidated = cp.invalidate_downstream("s3_frame")
    r2 = ExecutionRunner(_mock_engines(), ResourceAwarePolicy(), ResourceManager(), checkpoints=cp).run(g_w3)
    w3_result = {
        "workload": "W3_single_scene_edit_resume",
        "total_tasks": len(g_w3.tasks()),
        "initial_executed": len(r1.execution_order) - r1.cache_hits,
        "invalidated_tasks": invalidated,
        "resume_cache_hits": r2.cache_hits,
        "resume_reexecuted": len(r2.execution_order) - r2.cache_hits,
    }

    manifest = {
        "run_id": run_id,
        "mode": "mock_simulation",
        "note": "Deterministic mock benchmark (no real GPU inference). Real GPU runs are tracked separately.",
        "python": platform.python_version(),
        "os": platform.platform(),
        "repeats": repeats,
        "rows": summary_rows,
        "w3_checkpoint_resume": w3_result,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(summary_rows, indent=2), encoding="utf-8")

    # Generate Markdown report directly from measured raw data
    reports_dir = ROOT / "benchmarks" / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    md = [
        "# Scheduler Policy Comparison Report (Mock / Deterministic)",
        "",
        f"**Run ID:** `{run_id}` · **Mode:** `mock_simulation` *(non-GPU deterministic benchmark)* · **Repeats:** `{repeats}`",
        "",
        "> [!NOTE]",
        "> All figures below come from deterministic mock engine adapters (`benchmarks/run.py`) to isolate scheduler behavior, model switch counts, and CPU planning overhead. Real RTX 5060 GPU measurements are tracked separately and never mixed with simulated figures.",
        "",
        "## 1. Policy Comparison (W1, W2, W7)",
        "",
        "| Workload | Tasks | Policy | Failures | Median GPU Switches | Simulated Switch Overhead (s) | Median Scheduler CPU (ms) |",
        "|---|---:|---|---:|---:|---:|---:|",
    ]
    for row in summary_rows:
        md.append(
            f"| `{row['workload']}` | {row['tasks']} | `{row['policy']}` | {row['failures']} "
            f"| **{row['median_model_switches']}** | {row['median_simulated_switch_overhead_sec']}s "
            f"| {row['median_scheduler_cpu_ms']} ms |"
        )
    md.extend([
        "",
        "## 2. Single-Scene Edit & Checkpoint Resume (W3)",
        "",
        f"- **Total stages:** {w3_result['total_tasks']}",
        f"- **Invalidated after editing `s3_frame`:** `{', '.join(w3_result['invalidated_tasks'])}` ({len(w3_result['invalidated_tasks'])} stages)",
        f"- **Resume cache hits:** **{w3_result['resume_cache_hits']} / {w3_result['total_tasks']}** (only `{w3_result['resume_reexecuted']}` stages re-executed)",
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
