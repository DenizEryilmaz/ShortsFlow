# Scheduler Policy Comparison Report (Stateful Mock / GPUFlow 0.2.0)

**Run ID:** `20261202T121603Z-mock` · **Mode:** `stateful_mock_simulation` *(non-GPU deterministic benchmark)* · **Repeats:** `3`

> [!NOTE]
> All figures below come from deterministic stateful-VRAM mock engine adapters (`StatefulFakeProbe` + `MockEngineAdapter` on simulated 8192 MiB GPU with 600 MiB external VRAM) to isolate scheduler behavior, eviction, model load/switch counts, and CPU planning overhead. Real RTX 5060 GPU measurements are tracked separately and never mixed with simulated figures.

## 1. Policy Comparison (W1, W2, W7)

| Workload | Tasks | Policy | Failures | Median Model Loads | Median Model Switches | Simulated Load+Unload Overhead (s) | Median Scheduler CPU (ms) |
|---|---:|---|---:|---:|---:|---:|---:|
| `W1_single_engine_6scenes` | 18 | `sequential` | 0 | 12 | **11** | 177.0s | 0.0 ms |
| `W1_single_engine_6scenes` | 18 | `stage_batching` | 0 | 2 | **1** | 29.5s | 0.0 ms |
| `W1_single_engine_6scenes` | 18 | `resource_aware` | 0 | 2 | **1** | 29.5s | 0.0 ms |
| `W2_hybrid_12scenes` | 36 | `sequential` | 0 | 18 | **17** | 192.0s | 0.0 ms |
| `W2_hybrid_12scenes` | 36 | `stage_batching` | 0 | 3 | **2** | 34.0s | 0.0 ms |
| `W2_hybrid_12scenes` | 36 | `resource_aware` | 0 | 3 | **2** | 34.0s | 0.0 ms |
| `W7_high_fanout_300tasks` | 300 | `sequential` | 0 | 150 | **149** | 1600.0s | 16.0 ms |
| `W7_high_fanout_300tasks` | 300 | `stage_batching` | 0 | 3 | **2** | 34.0s | 15.0 ms |
| `W7_high_fanout_300tasks` | 300 | `resource_aware` | 0 | 3 | **2** | 34.0s | 78.0 ms |

## 2. Single-Scene Edit & Automatic Downstream Invalidation (W3)

- **Total stages:** 18
- **Trigger:** Modified `s3_frame` payload (`prompt_version: v1 -> v2`) without any manual invalidation call.
- **Resume cache hits:** **16 / 18** (only `2` stages re-executed automatically: `s3_frame`, `s3_clip`)

## Reproduce
```bash
python benchmarks/run.py
```
