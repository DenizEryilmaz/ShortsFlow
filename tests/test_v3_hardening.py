"""V3 Audit Regression & Cross-Process Integration Tests for ShortsFlow (V3-SF-01..07)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path
from unittest.mock import patch

import gpuflow
import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from studio import orchestrator, pipeline, providers, routes
from studio.app import create_app
from studio.demo_provider import demo_seed_store
from studio.metrics import SQLiteMetricsSink
from studio.store import Store


@pytest.mark.unit
def test_v3_sf_01_real_comfy_unload_contract_and_ephemeral_freevideo(tmp_path, monkeypatch):
    """providers.unload_comfy() sends POST /free, raises on HTTP error (never swallowed),
    and FreeVideo H3 is ephemeral (does NOT invoke ComfyUI unload)."""
    called: list[tuple[str, dict | None]] = []

    def fake_comfy(path, body=None):
        called.append((path, body))
        return {}

    monkeypatch.setenv("STUDIO_COMFY_MANAGE_MEMORY", "0")
    with patch.object(providers, "comfy", side_effect=fake_comfy):
        assert providers.unload_comfy() is False
    assert not called

    monkeypatch.setenv("STUDIO_COMFY_MANAGE_MEMORY", "1")
    with patch.object(providers, "comfy", side_effect=fake_comfy):
        assert providers.unload_comfy() is True
    assert called == [("queue", None), ("free", {"unload_models": True, "free_memory": True})]

    with patch.object(providers, "comfy", return_value={"queue_running": [[0, "busy"]]}) as request:
        with pytest.raises(providers.ResourceWait):
            providers.unload_comfy()
        request.assert_called_once_with("queue")

    # HTTP failure MUST raise RuntimeError, not silently return True
    with patch.object(providers, "comfy", side_effect=httpx.ConnectError("refused")):
        with pytest.raises(RuntimeError, match="ComfyUI VRAM"):
            providers.unload_comfy()

    # Engine adapter lifecycle separation
    dummy_state = orchestrator.EpisodeExecutionState(
        store=Store(tmp_path),
        job={"id": "j1", "owner": "u1"},
        project={"settings": {}},
        scenes_by_index={},
        characters={},
        voices={},
        assets=tmp_path,
        output=tmp_path,
        snapshot={},
        log=lambda _: None,
        total_scenes=0,
        produce_audio=lambda *a, **k: None,
        prepare_prompts=lambda *a, **k: None,
        produce_first=lambda *a, **k: None,
        produce_last=lambda *a, **k: None,
        produce_clip=lambda *a, **k: None,
    )
    img_adapter = orchestrator.ShortsFlowEngineAdapter("image", dummy_state, demo_mode=False)
    fv_adapter = orchestrator.ShortsFlowEngineAdapter("freevideo-h3", dummy_state, demo_mode=False)
    assert img_adapter.lifecycle_mode == "lazy"
    assert fv_adapter.lifecycle_mode == "ephemeral"

    # FreeVideo unload must NOT touch ComfyUI
    with patch.object(providers, "unload_comfy", side_effect=AssertionError("must not call comfy")):
        fv_adapter.unload("freevideo-h3")

    # Image unload MUST call providers.unload_comfy() and propagate failure
    with patch.object(providers, "unload_comfy", side_effect=RuntimeError("comfy offline")):
        with pytest.raises(RuntimeError, match="comfy offline"):
            img_adapter.unload("flux2-klein-4b")


@pytest.mark.unit
def test_v3_sf_02_separate_prompt_stage_and_real_health_probe(tmp_path):
    """Non-ASCII prompt translation runs in a dedicated GPU 'prompt' stage (not hidden inside CPU TTS),
    and production ComfyUI adapter health() probes ComfyUI /queue."""
    scenes = [{
        "id": "sc1",
        "title": "Başlangıç",
        "narration": "Merhaba dünya",
        "caption": "Merhaba",
        "visual_prompt": "Güneşli İstanbul sahili",  # non-ASCII -> triggers GPU LLM translation
        "end_prompt": "",
        "motion_prompt": "Yavaş kamera hareketi",
        "negative_prompt": "",
        "shot_mode": "camera",
        "duration": 5.0,
        "speaker_id": "",
        "character_ids": [],
    }]
    settings = {"image": "flux2-klein-4b", "script": "qwen3-vl:8b-instruct", "voice": "tr_TR-dfki-medium", "video": "still-motion"}
    graph = orchestrator.build_episode_graph(
        scenes, settings, {}, {}, pipeline._resolve_shot_engine, demo_mode=False
    )
    audio_task = graph.get("scene-01_audio")
    prompt_task = graph.get("scene-01_prompt")
    clip_task = graph.get("scene-01_clip")

    assert audio_task.engine == "tts" and audio_task.resources.effective_load_peak_vram_mb == 0
    assert prompt_task.engine == "llm" and prompt_task.resources.effective_load_peak_vram_mb > 0
    assert set(clip_task.depends_on) == {"scene-01_audio", "scene-01_prompt", "scene-01_first"}

    dummy_state = orchestrator.EpisodeExecutionState(
        store=Store(tmp_path), job={"id": "j1", "owner": "u1"}, project={"settings": settings},
        scenes_by_index={}, characters={}, voices={}, assets=tmp_path, output=tmp_path, snapshot={},
        log=lambda _: None, total_scenes=1,
        produce_audio=lambda *a, **k: None, prepare_prompts=lambda *a, **k: None,
        produce_first=lambda *a, **k: None, produce_last=lambda *a, **k: None, produce_clip=lambda *a, **k: None,
    )
    img_prod = orchestrator.ShortsFlowEngineAdapter("image", dummy_state, demo_mode=False)
    with patch.object(providers, "comfy", side_effect=RuntimeError("unreachable")):
        assert img_prod.health() is False
    with patch.object(providers, "comfy", return_value={"queue_running": []}):
        assert img_prod.health() is True


@pytest.mark.unit
def test_v3_sf_03_unverified_or_corrupt_asset_cannot_bypass_gpu_admission(tmp_path):
    """Deleted, corrupted, or foreign asset IDs MUST NOT set vram_mb=0; only verified owner assets qualify."""
    store = Store(tmp_path)
    good_png = tmp_path / "good.png"
    Image.new("RGB", (16, 16), "blue").save(good_png)
    valid_id = pipeline.save_generated_asset(store, "alice", good_png, "valid", ext="png")

    corrupt_png = tmp_path / "corrupt.png"
    corrupt_png.write_bytes(b"\x89PNG\r\n\x1a\nORIGINAL")
    corrupt_id = pipeline.save_generated_asset(store, "alice", corrupt_png, "corrupt", ext="png")
    # Tamper with file on disk after saving
    (store.root / "assets" / f"{corrupt_id}.png").write_bytes(b"TAMPERED_BYTES")

    settings = {"image": "flux2-klein-4b", "script": "qwen3-vl:8b-instruct", "voice": "v", "video": "still-motion"}
    base_scene = {
        "id": "s1", "title": "T", "narration": "Hi", "caption": "Hi",
        "visual_prompt": "A calm harbor", "end_prompt": "", "motion_prompt": "Slow push",
        "negative_prompt": "", "shot_mode": "camera", "duration": 5.0, "speaker_id": "", "character_ids": [],
    }

    # 1. Verified owner asset -> CPU-only reuse allowed
    g_valid = orchestrator.build_episode_graph(
        [{**base_scene, "first_asset": valid_id}], settings, {}, {}, pipeline._resolve_shot_engine,
        store=store, owner="alice", demo_mode=False,
    )
    assert g_valid.get("scene-01_first").resources.effective_load_peak_vram_mb == 0

    # 2. Foreign owner ("bob") referencing alice's asset -> MUST request GPU VRAM!
    g_foreign = orchestrator.build_episode_graph(
        [{**base_scene, "first_asset": valid_id}], settings, {}, {}, pipeline._resolve_shot_engine,
        store=store, owner="bob", demo_mode=False,
    )
    assert g_foreign.get("scene-01_first").resources.effective_load_peak_vram_mb > 0

    # 3. Tampered/corrupted asset on disk -> MUST request GPU VRAM!
    g_corrupt = orchestrator.build_episode_graph(
        [{**base_scene, "first_asset": corrupt_id}], settings, {}, {}, pipeline._resolve_shot_engine,
        store=store, owner="alice", demo_mode=False,
    )
    assert g_corrupt.get("scene-01_first").resources.effective_load_peak_vram_mb > 0

    # 4. Missing asset ID -> MUST request GPU VRAM!
    g_missing = orchestrator.build_episode_graph(
        [{**base_scene, "first_asset": "does-not-exist"}], settings, {}, {}, pipeline._resolve_shot_engine,
        store=store, owner="alice", demo_mode=False,
    )
    assert g_missing.get("scene-01_first").resources.effective_load_peak_vram_mb > 0

    admitted_digest = g_valid.get("scene-01_first").payload_copy()["reuse"]["sha256"]
    target = tmp_path / "scene-01-first.png"
    job = {"owner": "alice"}
    assert not pipeline.copy_verified_scene_asset(store, job, corrupt_id, target)
    assert not target.exists()

    (store.root / "assets" / f"{valid_id}.png").write_bytes(b"changed after admission")
    with pytest.raises(providers.ResourceWait, match="scene-01-first.png"):
        pipeline.copy_verified_scene_asset(store, job, valid_id, target, expected_digest=admitted_digest)
    assert not target.exists()


@pytest.mark.integration
def test_media_validation_of_wav_and_missing_probe(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(providers.MediaProbeUnavailable, match="ffprobe PATH"):
        providers.movie_duration(tmp_path / "speech.wav")
    monkeypatch.undo()
    if shutil.which("ffprobe") is None:
        pytest.skip("real-WAV checks require ffprobe")

    valid = tmp_path / "Türkçe ses örneği.wav"
    empty = tmp_path / "zero.wav"
    invalid = tmp_path / "invalid.wav"
    for path, frames in ((valid, b"\0\0" * 1_600), (empty, b"")):
        with wave.open(str(path), "wb") as audio:
            audio.setparams((1, 2, 16_000, 0, "NONE", "not compressed"))
            audio.writeframes(frames)
    invalid.write_bytes(b"invalid data" * 20)
    assert pipeline.validate_media(valid)
    assert not pipeline.validate_media(empty)
    assert not pipeline.validate_media(invalid)


def test_completed_metrics_remain_unique_on_checkpoint_resume(tmp_path):
    first = SQLiteMetricsSink(Store(tmp_path), mode="demo")
    resumed = SQLiteMetricsSink(Store(tmp_path), mode="demo")
    event = dict(timestamp="", job_id="job", task_id="scene-01", engine="tts", model="piper",
                 policy="stage_batching", status="completed")
    first.emit(gpuflow.TaskTelemetryEvent(**event, run_id="first"))
    resumed.emit(gpuflow.TaskTelemetryEvent(**event, run_id="resumed", cache_hit=True))
    values = {row['metric_name']: row['value'] for row in resumed.store.list_metrics()}
    assert values['shortsflow_gpuflow_tasks_total'] == 1
    assert values['shortsflow_gpuflow_cache_hits_total'] == 1


@pytest.mark.integration
def test_v3_sf_04_gpuflow_checkpoint_full_cache_hit_restart_e2e(tmp_path, monkeypatch):
    """Running pipeline.execute() a second time on the same job directory MUST resume 100% from
    GPUFlow checkpoints (0 adapter execute calls!) and still assemble final.mp4 in exact timeline order."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not installed on PATH")

    monkeypatch.setenv("STUDIO_DEMO_MODE", "1")
    monkeypatch.setattr(routes, "start", lambda _: None)

    async def owner(_request):
        return "local"

    api, store = routes.router(tmp_path, owner)
    demo_seed_store(store, "local")
    project = store.list("local", "project")[0]
    app = FastAPI()
    app.include_router(api)
    client = TestClient(app)

    resp = client.post(f"/api/studio/projects/{project['id']}/jobs", json={"kind": "render"})
    assert resp.status_code == 200
    job_id = resp.json()["id"]
    claimed = store.claim()
    assert claimed and claimed["id"] == job_id

    # Run 1: generates all stages and writes checkpoints.json
    res1 = pipeline.execute(store, claimed)
    cp_file = tmp_path / "jobs" / job_id / "checkpoints.json"
    assert cp_file.is_file()
    assert res1["scheduler"]["cache_hits"] == 0

    # Run 2 (simulated worker restart on same job): ZERO stage execute() calls!
    exec_calls: list[str] = []
    orig_exec = orchestrator.ShortsFlowEngineAdapter.execute

    def spy_exec(self, task, context=None):
        exec_calls.append(task.id)
        return orig_exec(self, task, context)

    with patch.object(orchestrator.ShortsFlowEngineAdapter, "execute", spy_exec):
        res2 = pipeline.execute(store, claimed)

    assert exec_calls == [], f"Expected 100% checkpoint hits on restart, but executed: {exec_calls}"
    assert res2["scheduler"]["cache_hits"] == len(res1["scheduler"]["execution_order"])
    assert [s["stem"] for s in res2["scenes"]] == ["scene-01", "scene-02", "scene-03"]
    assert (tmp_path / "jobs" / job_id / "final.mp4").is_file()


@pytest.mark.unit
def test_v3_sf_05_cancel_priority_over_failed_and_typed_resource_wait(tmp_path):
    """finish(..., 'failed') on a cancel_requested=1 job MUST finalize as 'cancelled',
    and GPUFlow retryable_resource failures propagate as providers.ResourceWait."""
    store = Store(tmp_path)
    job = store.submit("u1", "render", {})
    store.claim()
    store.cancel_job("u1", job["id"])

    # Racing exception path calls finish(..., 'failed') -> MUST still become 'cancelled'!
    eff = store.finish(job["id"], "failed", error="subprocess terminated", error_code="RuntimeError")
    assert eff == "cancelled"
    row = store.job("u1", job["id"])
    assert row["status"] == "cancelled"
    assert row["error_code"] == "CANCELLED"

    # Typed ResourceUnavailableError from GPUFlow -> providers.ResourceWait from run_episode_with_gpuflow
    rw_job = store.submit("u1", "render", {})
    scenes = [{
        "id": "s1", "title": "T", "narration": "Hi", "caption": "Hi",
        "visual_prompt": "calm harbor", "end_prompt": "", "motion_prompt": "slow push",
        "negative_prompt": "", "shot_mode": "camera", "duration": 5.0, "speaker_id": "", "character_ids": [],
    }]
    settings = {"image": "flux2-klein-4b", "script": "qwen3-vl:8b-instruct", "voice": "v", "video": "still-motion"}
    st = orchestrator.EpisodeExecutionState(
        store=store,
        job=rw_job,
        project={"settings": settings},
        scenes_by_index={1: scenes[0]},
        characters={},
        voices={},
        assets=tmp_path / "a",
        output=tmp_path / "o",
        snapshot={},
        log=lambda _: None,
        total_scenes=1,
        produce_audio=lambda *a, **k: (_ for _ in ()).throw(providers.ResourceWait("GPU busy")),
        prepare_prompts=lambda *a, **k: None,
        produce_first=lambda *a, **k: None,
        produce_last=lambda *a, **k: None,
        produce_clip=lambda *a, **k: None,
    )
    st.assets.mkdir(exist_ok=True)
    st.output.mkdir(exist_ok=True)
    with patch.dict(os.environ, {"STUDIO_DEMO_MODE": "1"}):
        with pytest.raises(providers.ResourceWait, match="GPU busy"):
            orchestrator.run_episode_with_gpuflow(st, scenes, pipeline._resolve_shot_engine)


@pytest.mark.integration
def test_v3_sf_06_multiprocess_worker_updates_api_prometheus_metrics(tmp_path, monkeypatch):
    """Detached studio.worker subprocess MUST persist GPUFlow counters into SQLite so a separate
    FastAPI process serves real cross-process Prometheus metrics on /api/studio/metrics."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not installed on PATH")

    monkeypatch.setenv("STUDIO_DEMO_MODE", "1")
    monkeypatch.setattr(routes, "start", lambda _: None)

    app = create_app(tmp_path, start_background_worker=False)
    with TestClient(app) as client:
        lib = client.get("/api/studio/library").json()
        project_id = lib["project"][0]["id"]
        resp = client.post(f"/api/studio/projects/{project_id}/jobs", json={"kind": "render"})
        assert resp.status_code == 200
        job_id = resp.json()["id"]

        # Execute the job in a REAL SEPARATE OS SUBPROCESS (studio.worker --once)
        env = {**os.environ, "STUDIO_DEMO_MODE": "1", "STUDIO_SCHEDULER_POLICY": "stage_batching"}
        proc = subprocess.run(
            [sys.executable, "-m", "studio.worker", str(tmp_path), "--once"],
            cwd=str(Path(__file__).resolve().parents[1]),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=True,
        )
        assert proc.returncode == 0
        assert (tmp_path / "worker.heartbeat").is_file()

        # Separate API process reads completed job & SQLite-persisted cross-process GPUFlow metrics!
        job_data = client.get(f"/api/studio/jobs/{job_id}").json()
        assert job_data["status"] == "completed"

        metrics = client.get("/api/studio/metrics")
        assert metrics.status_code == 200
        assert 'shortsflow_gpuflow_tasks_total{mode="demo",policy="stage_batching",status="completed"}' in metrics.text
        assert 'shortsflow_jobs_total{status="completed"} 1' in metrics.text


@pytest.mark.unit
def test_v3_sf_07_asgi_loopback_guard_blocks_remote_clients_without_opt_in(tmp_path, monkeypatch):
    """ASGI loopback middleware enforces STUDIO_ALLOW_REMOTE=1 even if launched directly via uvicorn --host 0.0.0.0."""
    monkeypatch.setenv("STUDIO_ALLOW_REMOTE", "0")
    app = create_app(tmp_path, start_background_worker=False)

    # Simulate a non-loopback client IP hitting ASGI app directly
    client_remote = TestClient(app, client=("203.0.113.5", 50000))
    resp_blocked = client_remote.get("/api/health")
    assert resp_blocked.status_code == 403

    # Loopback client works cleanly
    client_local = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    assert client_local.get("/api/health").status_code == 200
    assert client_local.get("/api/health", headers={"Host": "external.example"}).status_code == 403
    assert client_local.post("/api/health", headers={"Origin": "https://external.example"}).status_code == 403
    assert client_local.post("/api/health", headers={"Origin": "http://localhost:5173"}).status_code == 405

    # Explicit STUDIO_ALLOW_REMOTE=1 permits remote client
    monkeypatch.setenv("STUDIO_ALLOW_REMOTE", "1")
    assert client_remote.get("/api/health").status_code == 200
