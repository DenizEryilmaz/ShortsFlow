"""ShortsFlow cross-process SQLite Prometheus metrics exporter and GPUFlow EventSink (AUD-GF-013, V3-SF-06)."""
from __future__ import annotations

import threading
from collections import Counter
from pathlib import Path

from gpuflow import TaskTelemetryEvent


class RuntimeMetricsSink:
    """In-process EventSink kept for compatibility and unit tests."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.tasks_total: Counter[tuple[str, str]] = Counter()
        self.model_loads: Counter[str] = Counter()
        self.model_switches: Counter[str] = Counter()
        self.model_unloads: Counter[str] = Counter()
        self.cache_hits: Counter[str] = Counter()

    def emit(self, event: TaskTelemetryEvent) -> None:
        with self._lock:
            if event.event_kind == "task":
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


class SQLiteMetricsSink:
    """Cross-process transactional SQLite EventSink bridging detached worker -> API /metrics (V3-SF-06)."""

    def __init__(self, store, *, mode: str = "prod") -> None:
        self.store = store
        self.mode = "demo" if mode == "demo" else "prod"

    def emit(self, event: TaskTelemetryEvent) -> None:
        base_labels = {"policy": event.policy, "mode": self.mode}
        if event.event_kind == "task":
            completed_task = (event.job_id, event.task_id) if event.status == "completed" else None
            self.store.increment_metric(
                "shortsflow_gpuflow_tasks_total",
                {**base_labels, "status": event.status},
                1.0,
                completed_task=completed_task,
            )
        if event.model_load:
            self.store.increment_metric("shortsflow_gpuflow_model_loads_total", base_labels, 1.0)
        if event.model_switch:
            self.store.increment_metric("shortsflow_gpuflow_model_switches_total", base_labels, 1.0)
        if event.model_unload:
            self.store.increment_metric("shortsflow_gpuflow_model_unloads_total", base_labels, 1.0)
        if event.cache_hit:
            self.store.increment_metric("shortsflow_gpuflow_cache_hits_total", base_labels, 1.0)


GLOBAL_METRICS_SINK = RuntimeMetricsSink()


def _format_labels(labels: dict[str, str]) -> str:
    if not labels:
        return ""
    inner = ",".join(f'{k}="{str(v).replace(chr(34), "")}"' for k, v in sorted(labels.items()))
    return f"{{{inner}}}"


def render_prometheus_metrics(store, data_root: Path) -> str:
    """Render Prometheus exposition metrics directly from SQLite (cross-process safe, zero sensitive labels)."""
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

    metric_headers = {
        "shortsflow_gpuflow_tasks_total": "GPUFlow tasks executed by policy, mode, and status",
        "shortsflow_gpuflow_model_loads_total": "GPUFlow model loads by policy and mode",
        "shortsflow_gpuflow_model_switches_total": "GPUFlow model switches by policy and mode",
        "shortsflow_gpuflow_model_unloads_total": "GPUFlow model unloads by policy and mode",
        "shortsflow_gpuflow_cache_hits_total": "GPUFlow checkpoint cache hits by policy and mode",
    }
    persisted = store.list_metrics()
    grouped: dict[str, list[tuple[dict[str, str], float]]] = {k: [] for k in metric_headers}
    for row in persisted:
        name = row["metric_name"]
        if name in grouped:
            grouped[name].append((row["labels"], row["value"]))

    for name, help_text in metric_headers.items():
        lines.append(f"# HELP {name} {help_text}")
        lines.append(f"# TYPE {name} counter")
        for labels, val in grouped[name]:
            lines.append(f"{name}{_format_labels(labels)} {int(val)}")

    lines.append("# HELP shortsflow_info Static build info")
    lines.append("# TYPE shortsflow_info gauge")
    lines.append('shortsflow_info{version="1.0.0"} 1')
    return "\n".join(lines) + "\n"
