"""ShortsFlow Prometheus metrics exporter and live GPUFlow telemetry sink (AUD-GF-013, AUD-SF-006)."""
from __future__ import annotations

import threading
from collections import Counter
from pathlib import Path

from gpuflow import TaskTelemetryEvent


class RuntimeMetricsSink:
    """Thread-safe in-process EventSink aggregating real GPUFlow execution metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.tasks_total: Counter[tuple[str, str]] = Counter()
        self.model_loads: Counter[str] = Counter()
        self.model_switches: Counter[str] = Counter()
        self.model_unloads: Counter[str] = Counter()
        self.cache_hits: Counter[str] = Counter()

    def emit(self, event: TaskTelemetryEvent) -> None:
        with self._lock:
            if event.task_id != "__cleanup__":
                self.tasks_total[(event.policy, event.status)] += 1
            if event.model_load:
                self.model_loads[event.policy] += 1
            if event.model_switch:
                self.model_switches[event.policy] += 1
            if event.model_unload:
                self.model_unloads[event.policy] += 1
            if event.cache_hit:
                self.cache_hits[event.policy] += 1

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "tasks_total": dict(self.tasks_total),
                "model_loads": dict(self.model_loads),
                "model_switches": dict(self.model_switches),
                "model_unloads": dict(self.model_unloads),
                "cache_hits": dict(self.cache_hits),
            }


GLOBAL_METRICS_SINK = RuntimeMetricsSink()


def render_prometheus_metrics(store, data_root: Path) -> str:
    """Render Prometheus text exposition metrics without sensitive prompt/path labels."""
    counts: dict[str, int] = {}
    with store.connect() as db:
        for row in db.execute("SELECT status, count(*) AS cnt FROM jobs GROUP BY status").fetchall():
            counts[str(row["status"])] = int(row["cnt"])
    lines = [
        "# HELP shortsflow_jobs_total Number of jobs in SQLite store by status",
        "# TYPE shortsflow_jobs_total gauge",
    ]
    for status in (
        "queued",
        "running",
        "waiting_resource",
        "retry_wait",
        "cancel_requested",
        "completed",
        "failed",
        "cancelled",
    ):
        lines.append(f'shortsflow_jobs_total{{status="{status}"}} {counts.get(status, 0)}')

    snap = GLOBAL_METRICS_SINK.snapshot()
    lines.append("# HELP shortsflow_gpuflow_tasks_total GPUFlow tasks executed by policy and status")
    lines.append("# TYPE shortsflow_gpuflow_tasks_total counter")
    for (policy, status), count in sorted(snap["tasks_total"].items()):
        lines.append(f'shortsflow_gpuflow_tasks_total{{policy="{policy}",status="{status}"}} {count}')

    lines.append("# HELP shortsflow_gpuflow_model_switches_total GPUFlow model switches by policy")
    lines.append("# TYPE shortsflow_gpuflow_model_switches_total counter")
    for policy, count in sorted(snap["model_switches"].items()):
        lines.append(f'shortsflow_gpuflow_model_switches_total{{policy="{policy}"}} {count}')

    lines.append("# HELP shortsflow_gpuflow_model_loads_total GPUFlow model loads by policy")
    lines.append("# TYPE shortsflow_gpuflow_model_loads_total counter")
    for policy, count in sorted(snap["model_loads"].items()):
        lines.append(f'shortsflow_gpuflow_model_loads_total{{policy="{policy}"}} {count}')

    lines.append("# HELP shortsflow_info Static build info")
    lines.append("# TYPE shortsflow_info gauge")
    lines.append('shortsflow_info{version="1.0.0"} 1')
    return "\n".join(lines) + "\n"
