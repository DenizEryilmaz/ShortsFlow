"""Thin compatibility re-export shim over standalone GPUFlow >= 0.2.0 (AUD-X-002).

All DAG orchestration, resource management, admission planning, checkpointing, and
telemetry live exclusively in the standalone ``gpuflow`` package. ShortsFlow-specific
Prometheus exposition lives in ``studio.metrics``.
"""
from gpuflow import (  # noqa: F401
    ALLOWED_TRANSITIONS,
    AdmissionOutcome,
    AdmissionPlan,
    ArtifactRef,
    AutoSystemProbe,
    CpuOnlyProbe,
    EngineAdapter,
    ErrorCategory,
    EventSink,
    ExecutionContext,
    ExecutionReport,
    ExecutionRunner,
    GraphValidationError,
    InvalidTransitionError,
    JobState,
    MockEngineAdapter,
    MockResourceProbe,
    ModelResidency,
    ModelSpec,
    NvidiaSmiProbe,
    ResourceAwarePolicy,
    ResourceManager,
    ResourceSnapshot,
    ResourceSpec,
    ResourceUnavailableError,
    SchedulerDecision,
    SchedulerPolicy,
    SequentialPolicy,
    StageBatchingPolicy,
    StageCheckpointStore,
    StatefulFakeProbe,
    TaskCancelledError,
    TaskFailure,
    TaskFailureKind,
    TaskGraph,
    TaskResult,
    TaskSpec,
    TaskTelemetryEvent,
    TelemetryRecorder,
    assert_transition,
    file_sha256,
    manifest_digest,
    read_system_ram_mb,
    task_manifest_sha,
)

from ..metrics import GLOBAL_METRICS_SINK, RuntimeMetricsSink, SQLiteMetricsSink, render_prometheus_metrics  # noqa: F401
