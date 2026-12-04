"""V2 Audit Regression & Real GPUFlow Integration Tests (AUD-X-001, AUD-X-002, AUD-SF-001..004, 006)."""
from __future__ import annotations

import hashlib
from unittest.mock import patch

import gpuflow
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from studio import pipeline, routes
from studio.demo_provider import demo_seed_store
from studio.runtime import ExecutionRunner as ShimExecutionRunner
from studio.store import Store


@pytest.mark.unit
def test_aud_x_002_runtime_shim_is_single_source_of_truth():
    """studio.runtime must re-export standalone gpuflow with zero duplicate runtime modules."""
    assert ShimExecutionRunner is gpuflow.ExecutionRunner
    from pathlib import Path

    runtime_dir = Path(pipeline.__file__).resolve().parent / "runtime"
    py_files = sorted(p.name for p in runtime_dir.glob("*.py"))
    assert py_files == ["__init__.py"], f"Duplicate runtime modules found: {py_files}"


@pytest.mark.unit
def test_aud_sf_001_store_finish_cas_cancel_race_and_terminal_immutability(tmp_path):
    """If a running job receives cancel_job (cancel_requested=1), a racing store.finish(..., 'completed')
    MUST finalize it as 'cancelled' (never resurrect to 'completed'), and terminal states are immutable."""
    store = Store(tmp_path)
    job = store.submit("u1", "render", {})
    claimed = store.claim()
    assert claimed and claimed["id"] == job["id"]

    # User requests cancellation while worker is finishing
    store.cancel_job("u1", job["id"])

    # Racing worker tries to mark job completed -> CAS must convert to cancelled!
    final_status = store.finish(job["id"], "completed", result={"video": "final.mp4"})
    assert final_status == "cancelled"
    row = store.job("u1", job["id"])
    assert row["status"] == "cancelled"
    assert row["result"] is None
    assert row["error_code"] == "CANCELLED"

    # Subsequent finish() attempt on terminal state must NOT overwrite it
    after = store.finish(job["id"], "completed", result={"video": "overwrite.mp4"})
    assert after == "cancelled"
    assert store.job("u1", job["id"])["status"] == "cancelled"


@pytest.mark.unit
def test_aud_sf_002_recover_interrupted_jobs_caps_crash_loop(tmp_path):
    """Repeated worker crashes while running must fail terminally with CRASH_LOOP once attempt >= max_attempts."""
    store = Store(tmp_path)
    job = store.submit("u1", "render", {}, max_attempts=2)

    # Attempt 1 crashes -> recovers back to queued
    c1 = store.claim()
    assert c1["attempt"] == 1
    store.recover_interrupted_jobs()
    assert store.job("u1", job["id"])["status"] == "queued"

    # Attempt 2 crashes (attempt == max_attempts == 2) -> recovers to terminal failed CRASH_LOOP!
    c2 = store.claim()
    assert c2["attempt"] == 2
    store.recover_interrupted_jobs()
    row = store.job("u1", job["id"])
    assert row["status"] == "failed"
    assert row["error_code"] == "CRASH_LOOP"
    assert store.claim() is None


@pytest.mark.unit
def test_aud_sf_003_and_004_cached_stage_clears_stale_target_and_streaming_digest(tmp_path):
    """AUD-SF-003: A no-op generator cannot commit a stale target file under a new input manifest.
    AUD-SF-004: Streaming digest matches standard hashlib.sha256 on multi-MB files."""
    store = Store(tmp_path)
    job = store.submit("u1", "render", {})
    target = tmp_path / "scene-01.png"

    # 1. Seed a stale leftover file at target
    target.write_bytes(b"STALE_OLD_FRAME_DATA" * 20)

    # 2. A broken/no-op generator does nothing -> cached_stage MUST unlink stale target first & fail!
    with pytest.raises(RuntimeError):
        pipeline.cached_stage(store, job, target, ["new_prompt_v2"], lambda: None)
    assert not target.exists()

    # 3. Streaming digest check on 2.5 MB file
    big_file = tmp_path / "big.bin"
    payload = b"0123456789abcdef" * (160 * 1024)  # 2.56 MB (> 2 chunks)
    big_file.write_bytes(payload)
    assert pipeline.digest(big_file) == hashlib.sha256(payload).hexdigest()


@pytest.mark.integration
@pytest.mark.parametrize("policy_name", ["stage_batching", "sequential", "resource_aware"])
def test_aud_x_001_demo_render_runs_through_real_gpuflow_runner(tmp_path, monkeypatch, policy_name):
    """pipeline.render() MUST execute via real gpuflow.ExecutionRunner.run(), preserve exact
    timeline ordering across all 3 policies, emit telemetry.jsonl, and update /api/studio/metrics."""
    monkeypatch.setenv("STUDIO_DEMO_MODE", "1")
    monkeypatch.setenv("STUDIO_SCHEDULER_POLICY", policy_name)
    monkeypatch.setattr(routes, "start", lambda _: None)

    async def owner(_request):
        return "local"

    api, store = routes.router(tmp_path, owner)
    demo_seed_store(store, "local")
    project = store.list("local", "project")[0]

    app = FastAPI()
    app.include_router(api)
    client = TestClient(app)

    run_calls: list[str] = []
    orig_run = gpuflow.ExecutionRunner.run

    def spy_run(self, graph, *args, **kwargs):
        run_calls.append(self.policy.name)
        return orig_run(self, graph, *args, **kwargs)

    with patch.object(gpuflow.ExecutionRunner, "run", spy_run):
        resp = client.post(f"/api/studio/projects/{project['id']}/jobs", json={"kind": "render"})
        assert resp.status_code == 200
        job_id = resp.json()["id"]
        claimed = store.claim()
        assert claimed and claimed["id"] == job_id
        res = pipeline.execute(store, claimed)
        store.finish(job_id, "completed", result=res)

    # Verified real GPUFlow execution (AUD-X-001)!
    assert run_calls == [policy_name]
    assert res["scheduler"]["policy"] == policy_name
    assert [s["stem"] for s in res["scenes"]] == ["scene-01", "scene-02", "scene-03"]
    assert (tmp_path / "jobs" / job_id / "telemetry.jsonl").is_file()
    assert (tmp_path / "jobs" / job_id / "final.mp4").is_file()

    # Verified Prometheus metrics reflect live cross-process SQLite GPUFlow execution (AUD-SF-006, V3-SF-06)!
    metrics = client.get("/api/studio/metrics")
    assert metrics.status_code == 200
    assert f'shortsflow_gpuflow_tasks_total{{mode="demo",policy="{policy_name}",status="completed"}}' in metrics.text
