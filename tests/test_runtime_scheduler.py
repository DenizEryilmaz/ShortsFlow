"""Unit & contract tests for ShortsFlow runtime shim (backed by standalone GPUFlow 0.2.0)."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from studio.orchestrator import SHORTSFLOW_ENGINE_RANK, SHORTSFLOW_STAGE_RANK
from studio.routes import router
from studio.runtime import (
    ArtifactRef,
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
    StatefulFakeProbe,
    TaskGraph,
    TaskResult,
    TaskSpec,
    TelemetryRecorder,
    assert_transition,
    file_sha256,
)


@pytest.mark.unit
def test_sf102_state_machine_enforces_valid_and_terminal_transitions():
    assert assert_transition(JobState.QUEUED, JobState.RUNNING) == JobState.RUNNING
    assert assert_transition(JobState.RUNNING, JobState.CANCEL_REQUESTED) == JobState.CANCEL_REQUESTED
    assert assert_transition(JobState.CANCEL_REQUESTED, JobState.CANCELLED) == JobState.CANCELLED
    assert assert_transition(JobState.RUNNING, JobState.WAITING_RESOURCE) == JobState.WAITING_RESOURCE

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

    res1 = TaskResult(
        task_id="s1_frame",
        artifacts={"frame": ArtifactRef(path=str(art1), sha256=file_sha256(art1), media_type="image/png")},
        producer_model="comfyui:flux2",
    )
    res2 = TaskResult(
        task_id="s1_clip",
        artifacts={"clip": ArtifactRef(path=str(art2), sha256=file_sha256(art2), media_type="video/mp4")},
        producer_model="ltxv:ltx2b",
    )
    store.record_completed("s1_frame", "m1", res1, engine="comfyui", model="flux2")
    store.record_completed("s1_clip", "m2", res2, dependencies=["s1_frame"], engine="ltxv", model="ltx2b")

    reloaded = StageCheckpointStore(cp_file)
    assert reloaded.is_valid("s1_frame", "m1") is True
    assert reloaded.is_valid("s1_clip", "m2") is True

    art1.write_bytes(b"CORRUPTED")
    assert reloaded.is_valid("s1_frame", "m1") is False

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
    """4-scene hybrid workload: each scene has audio (CPU) -> first_frame (FLUX 4.5GB) -> clip (lipsync/ltxv)."""
    tasks = []
    video_engines = [
        ("lipsync", "ditto", 2600, 200),
        ("ltxv-distilled", "ltx2b", 4800, 400),
        ("lipsync", "ditto", 2600, 200),
        ("ltxv-distilled", "ltx2b", 4800, 400),
    ]
    for i, (v_eng, v_mod, mvram, wvram) in enumerate(video_engines, 1):
        tasks.append(TaskSpec(id=f"s{i}_audio", engine="tts", model="kokoro", stage="audio", resources=ResourceSpec(vram_mb=0, ram_mb=512), timeline_index=i))
        tasks.append(TaskSpec(id=f"s{i}_frame", engine="image", model="flux2", stage="first_frame", depends_on=(f"s{i}_audio",), resources=ResourceSpec(model_vram_mb=4200, workspace_vram_mb=300, ram_mb=1536), timeline_index=i, estimated_load_sec=8.0))
        tasks.append(TaskSpec(id=f"s{i}_clip", engine=v_eng, model=v_mod, stage="clip", depends_on=(f"s{i}_frame",), resources=ResourceSpec(model_vram_mb=mvram, workspace_vram_mb=wvram, ram_mb=1536), timeline_index=i, estimated_load_sec=12.0))
    return TaskGraph(tasks)


@pytest.mark.unit
def test_sf203_three_scheduler_policies_compare_model_switches_and_preserve_timeline(tmp_path):
    graph = _build_hybrid_4scene_graph()
    vram_map = {"kokoro": 0, "flux2": 4200, "ditto": 2600, "ltx2b": 4800}
    reports = {}

    policies = (
        SequentialPolicy(),
        StageBatchingPolicy(stage_rank=SHORTSFLOW_STAGE_RANK, engine_rank=SHORTSFLOW_ENGINE_RANK),
        ResourceAwarePolicy(),
    )
    for policy in policies:
        probe = StatefulFakeProbe(total_vram_mb=8192, external_vram_mb=500)
        engines = {
            "tts": MockEngineAdapter("tts", stateful_probe=probe, model_vram_map=vram_map),
            "image": MockEngineAdapter("image", stateful_probe=probe, model_vram_map=vram_map, load_sec=8.0),
            "lipsync": MockEngineAdapter("lipsync", stateful_probe=probe, model_vram_map=vram_map, load_sec=10.0),
            "ltxv-distilled": MockEngineAdapter("ltxv-distilled", stateful_probe=probe, model_vram_map=vram_map, load_sec=12.0),
        }
        rm = ResourceManager(probe, vram_safety_margin_mb=512)
        telemetry = TelemetryRecorder(tmp_path / f"{policy.name}.jsonl")
        runner = ExecutionRunner(engines, policy, rm, telemetry=telemetry, job_id=f"bench-{policy.name}")
        reports[policy.name] = runner.run(graph)

    for name, rep in reports.items():
        assert rep.status == "completed", name
        assert len(rep.execution_order) == 12
        assert rep.timeline_order == [t.id for t in graph.timeline_order()]

    # Stage batching & Resource-aware drastically cut GPU model loads/switches vs Sequential (8 loads/7 switches -> 3 loads/2 switches!)
    assert reports["sequential"].model_loads == 8
    assert reports["sequential"].model_switches == 7
    assert reports["stage_batching"].model_loads == 3
    assert reports["stage_batching"].model_switches == 2
    assert reports["resource_aware"].model_loads == 3
    assert reports["resource_aware"].model_switches == 2


@pytest.mark.unit
def test_sf201_resource_manager_rejects_oversized_task_and_supports_checkpoint_resume(tmp_path):
    oversized = TaskGraph([TaskSpec(id="huge", engine="image", model="wan14b", resources=ResourceSpec(vram_mb=12000))])
    rm = ResourceManager(MockResourceProbe(total_vram_mb=8192, free_vram_mb=7500))
    rep = ExecutionRunner({"image": MockEngineAdapter("image")}, ResourceAwarePolicy(), rm).run(oversized)
    assert rep.status == "failed"
    assert "kapasitesini aşıyor" in rep.failed_tasks["huge"]

    cp = StageCheckpointStore(tmp_path / "resume_cp.json")
    g = _build_hybrid_4scene_graph()
    engines1 = {k: MockEngineAdapter(k) for k in ("tts", "image", "lipsync", "ltxv-distilled")}
    rep1 = ExecutionRunner(engines1, ResourceAwarePolicy(), ResourceManager(MockResourceProbe()), checkpoints=cp).run(g)
    assert rep1.status == "completed" and rep1.cache_hits == 0

    engines2 = {k: MockEngineAdapter(k) for k in ("tts", "image", "lipsync", "ltxv-distilled")}
    rep2 = ExecutionRunner(engines2, ResourceAwarePolicy(), ResourceManager(MockResourceProbe()), checkpoints=cp).run(g)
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
    assert "shortsflow_gpuflow_tasks_total" in resp.text
    assert "shortsflow_info" in resp.text
