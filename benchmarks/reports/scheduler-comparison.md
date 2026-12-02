# Scheduler Policy Comparison Report (Mock / Deterministic)

**Run ID:** `20261202T112803Z-mock` · **Mode:** `mock_simulation` *(non-GPU deterministic benchmark)* · **Repeats:** `3`

> [!NOTE]
> All figures below come from deterministic mock engine adapters (`benchmarks/run.py`) to isolate scheduler behavior, model switch counts, and CPU planning overhead. Real RTX 5060 GPU measurements are tracked separately and never mixed with simulated figures.

## 1. Policy Comparison (W1, W2, W7)

| Workload | Tasks | Policy | Failures | Median GPU Switches | Simulated Switch Overhead (s) | Median Scheduler CPU (ms) |
|---|---:|---|---:|---:|---:|---:|
| `W1_single_engine_6scenes` | 18 | `sequential` | 0 | **12** | 175.0s | 0.0 ms |
| `W1_single_engine_6scenes` | 18 | `stage_batching` | 0 | **2** | 27.5s | 0.0 ms |
| `W1_single_engine_6scenes` | 18 | `resource_aware` | 0 | **2** | 27.5s | 0.0 ms |
| `W2_hybrid_12scenes` | 36 | `sequential` | 0 | **18** | 191.0s | 0.0 ms |
| `W2_hybrid_12scenes` | 36 | `stage_batching` | 0 | **3** | 32.5s | 0.0 ms |
| `W2_hybrid_12scenes` | 36 | `resource_aware` | 0 | **3** | 32.5s | 0.0 ms |
| `W7_high_fanout_300tasks` | 300 | `sequential` | 0 | **150** | 1599.0s | 0.0 ms |
| `W7_high_fanout_300tasks` | 300 | `stage_batching` | 0 | **3** | 32.5s | 16.0 ms |
| `W7_high_fanout_300tasks` | 300 | `resource_aware` | 0 | **3** | 32.5s | 46.0 ms |

## 2. Single-Scene Edit & Checkpoint Resume (W3)

- **Total stages:** 18
- **Invalidated after editing `s3_frame`:** `s3_frame, s3_clip` (2 stages)
- **Resume cache hits:** **16 / 18** (only `2` stages re-executed)

## Reproduce
```bash
python benchmarks/run.py
```
