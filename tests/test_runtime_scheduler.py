"""Unit & contract tests for M2+M4 runtime: states, checkpoints, DAG, resources, 3 scheduler policies & telemetry."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from studio.routes import router
from studio.runtime import (
    ExecutionRunner,
    GraphValidationError,
    InvalidTransitionError,
    JobState,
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
    assert_transition,
)


@pytest.mark.unit
def test_sf102_state_machine_enforces_valid_and_terminal_transitions():
    assert assert_transition(JobState.QUEUED, JobState.RUNNING) == JobState.RUNNING
    assert assert_transition(JobState.RUNNING, JobState.CANCEL_REQUESTED) == JobState.CANCEL_REQUESTED
    assert assert_transition(JobState.CANCEL_REQUESTED, JobState.CANCELLED) == JobState.CANCELLED
    assert assert_transition(JobState.RUNNING, JobState.WAITING_RESOURCE) == JobState.WAITING_RESOURCE

    # Terminal states cannot be reopened
    for terminal in (JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED):
        with pytest.raises(InvalidTransitionError):
            assert_transition(terminal, JobState.RUNNING)


@pytest.mark.unit
def test_sf103_stage_checkpoints_resume_and_invalidate_downstream(tmp_path):
    cp_file = tmp_path / "checkpoints.json"
    store = StageCheckpointStore(cp_file)
    art1 = tmp_path / "scene-01.png"
    art2 = tmp_path / "scene-01.mp4"
    art1.write_bytes(b"png-frame-data")
    art2.write_bytes(b"mp4-clip-data")

    store.record_completed("s1_frame", "m1", artifact_path=art1, engine="comfyui", model="flux2")
    store.record_completed("s1_clip", "m2", artifact_path=art2, dependencies=["s1_frame"], engine="ltxv", model="ltx2b")

    # Reload from disk -> both valid
    reloaded = StageCheckpointStore(cp_file)
    assert reloaded.is_valid("s1_frame", "m1") is True
    assert reloaded.is_valid("s1_clip", "m2") is True

    # Corrupted artifact fails validation
    art1.write_bytes(b"CORRUPTED")
    assert reloaded.is_valid("s1_frame", "m1") is False

    # Upstream invalidation cascades to downstream dependents
    removed = reloaded.invalidate_downstream("s1_frame")
    assert set(removed) == {"s1_frame", "s1_clip"}
    assert reloaded.get("s1_clip") is None


@pytest.mark.unit
def test_sf202_task_graph_validates_cycles_missing_deps_and_duplicates():
    with pytest.raises(GraphValidationError):
        TaskGraph([TaskSpec(id="a", engine="m", model="x", depends_on=("missing",))])
    with pytest.raises(GraphValidationError):
        TaskGraph([
            TaskSpec(id="a", engine="m", model="x"),
            TaskSpec(id="a", engine="m", model="x"),
        ])
    with pytest.raises(GraphValidationError):
        TaskGraph([
            TaskSpec(id="a", engine="m", model="x", depends_on=("b",)),
            TaskSpec(id="b", engine="m", model="x", depends_on=("a",)),
        ])


def _build_hybrid_4scene_graph() -> TaskGraph:
    """4-scene hybrid workload: each scene has audio (CPU) -> keyframe (FLUX 4.5GB) -> video (lipsync/ltxv/h3)."""
    tasks = []
    video_engines = [("lipsync", "ditto", 2800), ("ltxv-distilled", "ltx2b", 5200), ("lipsync", "ditto", 2800), ("ltxv-distilled", "ltx2b", 5200)]
    for i, (v_eng, v_mod, v_vram) in enumerate(video_engines, 1):
        tasks.append(TaskSpec(id=f"s{i}_audio", engine="tts", model="kokoro", stage="audio", resources=ResourceSpec(vram_mb=0, ram_mb=512), timeline_index=i))
        tasks.append(TaskSpec(id=f"s{i}_frame", engine="comfyui", model="flux2", stage="keyframe", depends_on=(f"s{i}_audio",), resources=ResourceSpec(vram_mb=4500, ram_mb=2048), timeline_index=i, estimated_load_sec=8.0))
        tasks.append(TaskSpec(id=f"s{i}_clip", engine=v_eng, model=v_mod, stage="video", depends_on=(f"s{i}_frame",), resources=ResourceSpec(vram_mb=v_vram, ram_mb=2048), timeline_index=i, estimated_load_sec=12.0))
    return TaskGraph(tasks)


@pytest.mark.unit
def test_sf203_three_scheduler_policies_compare_model_switches_and_preserve_timeline(tmp_path):
    graph = _build_hybrid_4scene_graph()
    reports = {}

    for policy in (SequentialPolicy(), StageBatchingPolicy(), ResourceAwarePolicy()):
        engines = {
            "tts": MockEngineAdapter("tts"),
            "comfyui": MockEngineAdapter("comfyui", load_sec=8.0),
            "lipsync": MockEngineAdapter("lipsync", load_sec=10.0),
            "ltxv-distilled": MockEngineAdapter("ltxv-distilled", load_sec=12.0),
        }
        rm = ResourceManager(MockResourceProbe(total_vram_mb=8192, free_vram_mb=7200))
        telemetry = TelemetryRecorder(tmp_path / f"{policy.name}.jsonl")
        runner = ExecutionRunner(engines, policy, rm, telemetry=telemetry, job_id=f"bench-{policy.name}")
        reports[policy.name] = runner.run(graph)

    # All 3 policies complete all 12 tasks and preserve original timeline order
    for name, rep in reports.items():
        assert rep.status == "completed", name
        assert len(rep.execution_order) == 12
        assert rep.timeline_order == [t.id for t in graph.timeline_order()]

    # Stage batching & Resource-aware drastically cut GPU model switches vs Sequential (8 switches -> 3 switches!)
    assert reports["sequential"].model_switches == 8
    assert reports["stage_batching"].model_switches == 3
    assert reports["resource_aware"].model_switches == 3


@pytest.mark.unit
def test_sf201_resource_manager_rejects_oversized_task_and_supports_checkpoint_resume(tmp_path):
    # Oversized 12 GB task rejected cleanly on 8 GB GPU
    oversized = TaskGraph([TaskSpec(id="huge", engine="comfyui", model="wan14b", resources=ResourceSpec(vram_mb=12000))])
    rm = ResourceManager(MockResourceProbe(total_vram_mb=8192, free_vram_mb=7500))
    rep = ExecutionRunner({"comfyui": MockEngineAdapter("comfyui")}, ResourceAwarePolicy(), rm).run(oversized)
    assert rep.status == "failed"
    assert "kapasitesini aşıyor" in rep.failed_tasks["huge"]

    # Checkpoint resume skips already-completed stages on second run
    cp = StageCheckpointStore(tmp_path / "resume_cp.json")
    g = _build_hybrid_4scene_graph()
    engines1 = {k: MockEngineAdapter(k) for k in ("tts", "comfyui", "lipsync", "ltxv-distilled")}
    rep1 = ExecutionRunner(engines1, ResourceAwarePolicy(), ResourceManager(), checkpoints=cp).run(g)
    assert rep1.status == "completed" and rep1.cache_hits == 0

    engines2 = {k: MockEngineAdapter(k) for k in ("tts", "comfyui", "lipsync", "ltxv-distilled")}
    rep2 = ExecutionRunner(engines2, ResourceAwarePolicy(), ResourceManager(), checkpoints=cp).run(g)
    assert rep2.status == "completed" and rep2.cache_hits == 12
    assert all(len(e.executed_ids) == 0 for e in engines2.values())


@pytest.mark.integration
def test_sf301_prometheus_metrics_endpoint(tmp_path):
    async def owner(_request):
        return "alice"

    api, store = router(tmp_path, owner)
    store.submit("alice", "render", {})
    app = FastAPI()
    app.include_router(api)
    client = TestClient(app)

    resp = client.get("/api/studio/metrics")
    assert resp.status_code == 200
    assert 'shortsflow_jobs_total{status="queued"} 1' in resp.text
    assert "shortsflow_info" in resp.text
