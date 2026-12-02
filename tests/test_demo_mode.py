"""End-to-end GPU-free Demo Mode verification (SF-401)."""
from __future__ import annotations

import shutil
import zipfile
import io

import pytest
from fastapi.testclient import TestClient

from studio import pipeline
from studio.app import create_app
from studio.store import Store


@pytest.mark.integration
def test_demo_mode_seeds_and_renders_full_video_without_gpu(tmp_path, monkeypatch):
    if shutil.which('ffmpeg') is None:
        pytest.skip('ffmpeg not installed on PATH')

    monkeypatch.setenv('STUDIO_DEMO_MODE', '1')
    import studio.routes as routes
    monkeypatch.setattr(routes, 'start', lambda _: None)
    app = create_app(tmp_path, start_background_worker=False)

    with TestClient(app) as client:
        # 1. System status advertises demo_mode=True and all services ready
        sys_resp = client.get('/api/studio/system/status')
        assert sys_resp.status_code == 200
        assert sys_resp.json()['demo_mode'] is True

        # 2. Sample demo series & episode auto-seeded on empty DB
        lib = client.get('/api/studio/library').json()
        assert len(lib['series']) == 1
        assert len(lib['project']) == 1
        project_id = lib['project'][0]['id']

        # 3. Queue full render job (no Ollama, no ComfyUI, no Piper/Kokoro, no GPU!)
        job_resp = client.post(f'/api/studio/projects/{project_id}/jobs', json={'kind': 'render'})
        assert job_resp.status_code == 200
        job_id = job_resp.json()['id']

        # 4. Execute through real 3-phase pipeline
        store = Store(tmp_path)
        claimed = store.claim()
        assert claimed is not None and claimed['id'] == job_id
        result = pipeline.execute(store, claimed)
        store.finish(claimed['id'], 'completed', result)

        assert result['video'].endswith('final.mp4')
        assert result['duration'] >= 14.0
        assert len(result['scenes']) == 3

        # 5. Export bundle contains final.mp4, captions.srt, and per-scene clips
        zresp = client.get(f'/api/studio/jobs/{job_id}/export.zip')
        assert zresp.status_code == 200
        with zipfile.ZipFile(io.BytesIO(zresp.content)) as zf:
            names = set(zf.namelist())
            assert 'final.mp4' in names
            assert 'captions.srt' in names
            assert 'scenes/scene-01.mp4' in names
