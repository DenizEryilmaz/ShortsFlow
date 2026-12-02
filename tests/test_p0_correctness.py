"""P0 Correctness & Safety regression tests for SF-001 through SF-006."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from studio import llm
from studio.pipeline import cached_stage
from studio.routes import router
from studio.store import Store


# ---------------------------------------------------------------------------
# SF-001: SQLite WAL, busy_timeout, schema versioning & online backup
# ---------------------------------------------------------------------------
def test_sf001_sqlite_wal_busy_timeout_migration_and_backup(tmp_path):
    store = Store(tmp_path)
    with store.connect() as db:
        mode = db.execute('PRAGMA journal_mode').fetchone()[0].lower()
        busy = db.execute('PRAGMA busy_timeout').fetchone()[0]
        user_ver = db.execute('PRAGMA user_version').fetchone()[0]
        cols = {row['name'] for row in db.execute('PRAGMA table_info(jobs)').fetchall()}
    assert mode == 'wal'
    assert busy >= 30000
    assert user_ver >= 2
    assert {'attempt', 'max_attempts', 'next_attempt_at', 'cancel_requested', 'error_code'}.issubset(cols)

    # Legacy v0 database (without new columns) migrates cleanly on Store open
    legacy_dir = tmp_path / 'legacy'
    legacy_dir.mkdir()
    legacy_db = sqlite3.connect(legacy_dir / 'studio.sqlite3')
    legacy_db.executescript('''
        CREATE TABLE documents (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, kind TEXT NOT NULL,
            revision INTEGER NOT NULL, data TEXT NOT NULL,
            created TEXT NOT NULL, updated TEXT NOT NULL
        );
        CREATE TABLE revisions (
            id TEXT NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL,
            created TEXT NOT NULL, PRIMARY KEY(id, revision)
        );
        CREATE TABLE jobs (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, project_id TEXT,
            kind TEXT NOT NULL, status TEXT NOT NULL, snapshot TEXT NOT NULL,
            result TEXT, error TEXT, created TEXT NOT NULL, updated TEXT NOT NULL
        );
        CREATE TABLE events (
            id INTEGER PRIMARY KEY, job_id TEXT NOT NULL,
            created TEXT NOT NULL, message TEXT NOT NULL
        );
    ''')
    legacy_db.execute(
        "INSERT INTO jobs VALUES('j1','alice',NULL,'script','queued','{}',NULL,NULL,'2026-01-01','2026-01-01')"
    )
    legacy_db.commit()
    legacy_db.close()

    migrated = Store(legacy_dir)
    job = migrated.job('alice', 'j1')
    assert job is not None and job['status'] == 'queued'
    assert job['attempt'] == 0 and job['cancel_requested'] == 0

    # WAL-safe online backup produces a readable standalone SQLite copy
    backup_path = tmp_path / 'backups' / 'snapshot.sqlite3'
    migrated.backup_to(backup_path)
    assert backup_path.is_file()
    bconn = sqlite3.connect(backup_path)
    assert bconn.execute('SELECT count(*) FROM jobs').fetchone()[0] == 1
    bconn.close()


# ---------------------------------------------------------------------------
# SF-002: Unified config contract (STUDIO_LLM_* > LLM_* > default)
# ---------------------------------------------------------------------------
def test_sf002_config_precedence_validation_and_live_http(monkeypatch):
    from studio import config

    monkeypatch.delenv('STUDIO_LLM_BASE_URL', raising=False)
    monkeypatch.delenv('LLM_BASE_URL', raising=False)
    monkeypatch.delenv('STUDIO_LLM_MODEL', raising=False)
    monkeypatch.delenv('LLM_MODEL', raising=False)

    # Legacy LLM_* works when STUDIO_LLM_* is absent
    monkeypatch.setenv('LLM_BASE_URL', 'http://127.0.0.1:9999/v1')
    monkeypatch.setenv('LLM_MODEL', 'legacy-model')
    assert llm.base_url() == 'http://127.0.0.1:9999/v1'
    assert llm.model_name() == 'legacy-model'

    # STUDIO_LLM_* takes deterministic precedence over legacy LLM_*
    monkeypatch.setenv('STUDIO_LLM_BASE_URL', 'http://127.0.0.1:8888/v1/')
    monkeypatch.setenv('STUDIO_LLM_MODEL', 'studio-model')
    assert llm.base_url() == 'http://127.0.0.1:8888/v1'
    assert llm.model_name() == 'studio-model'

    # Invalid URL raises clear ValueError
    monkeypatch.setenv('STUDIO_LLM_BASE_URL', 'not-a-valid-url')
    with pytest.raises(ValueError):
        config.get_config()

    # Verify HTTP request actually targets STUDIO_LLM_BASE_URL & STUDIO_LLM_MODEL
    captured = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            length = int(self.headers.get('Content-Length', '0'))
            body = json.loads(self.rfile.read(length).decode('utf-8'))
            captured['path'] = self.path
            captured['model'] = body.get('model')
            resp = json.dumps({
                'choices': [{'message': {'content': '{"ok": true}'}}]
            }).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

    server = HTTPServer(('127.0.0.1', 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv('STUDIO_LLM_BASE_URL', f'http://127.0.0.1:{port}/v1')
        monkeypatch.setenv('STUDIO_LLM_MODEL', 'verified-mock-model')
        from pydantic import BaseModel

        class Ping(BaseModel):
            ok: bool

        parsed, _ = llm.generate_json('ping', Ping)
        assert parsed == {'ok': True}
        assert captured['path'] == '/v1/chat/completions'
        assert captured['model'] == 'verified-mock-model'
    finally:
        server.shutdown()
        server.server_close()


# ---------------------------------------------------------------------------
# SF-003: Cache invalidation on stale target & corrupted cache artifact
# ---------------------------------------------------------------------------
def test_sf003_cached_stage_rejects_stale_target_and_corrupted_cache(tmp_path):
    store = Store(tmp_path / 'state')
    job = store.submit('alice', 'render', {})
    target = tmp_path / 'frame.png'
    calls = []

    def make_v1():
        calls.append('v1')
        target.write_bytes(b'artifact-version-1-valid-payload')

    def make_v2():
        calls.append('v2')
        target.write_bytes(b'artifact-version-2-new-payload')

    # Generate for seed=1
    assert cached_stage(store, job, target, {'seed': 1}, make_v1) is True
    assert target.read_bytes() == b'artifact-version-1-valid-payload'
    assert len(calls) == 1

    # Same inputs with existing matching target -> cache hit, 0 new calls
    assert cached_stage(store, job, target, {'seed': 1}, make_v1) is False
    assert len(calls) == 1

    # CRITICAL SF-003: Existing stale target on disk with DIFFERENT inputs MUST regenerate!
    assert cached_stage(store, job, target, {'seed': 2}, make_v2) is True
    assert target.read_bytes() == b'artifact-version-2-new-payload'
    assert calls == ['v1', 'v2']

    # Corrupted cache file (digest mismatch vs sidecar manifest) MUST regenerate!
    cache_files = list((store.root / 'cache').rglob('*.png'))
    assert cache_files
    for cf in cache_files:
        cf.write_bytes(b'CORRUPTED')
    target.unlink()
    assert cached_stage(store, job, target, {'seed': 2}, make_v2) is True
    assert target.read_bytes() == b'artifact-version-2-new-payload'
    assert len(calls) == 3


# ---------------------------------------------------------------------------
# SF-004: Retry budget, backoff & non-starvation on ResourceWait
# ---------------------------------------------------------------------------
def test_sf004_resource_wait_does_not_starve_other_jobs_and_caps_retries(tmp_path):
    store = Store(tmp_path)
    j1 = store.submit('alice', 'render', {'name': 'heavy'})
    j2 = store.submit('alice', 'script', {'name': 'light'})

    claimed1 = store.claim()
    assert claimed1['id'] == j1['id']

    # j1 hits ResourceWait -> deferred into future; j2 MUST be claimed next (no head-of-line starvation)
    status1 = store.requeue_for_retry(j1['id'], 'waiting_resource', 'RAM low', 'RESOURCE_WAIT', delay_seconds=60)
    assert status1 == 'waiting_resource'

    claimed2 = store.claim()
    assert claimed2 is not None and claimed2['id'] == j2['id']

    # Exhaust retry budget for j1 across real claim -> requeue cycles -> transitions to terminal 'failed'
    store.requeue_for_retry(j1['id'], 'waiting_resource', 'RAM low', 'RESOURCE_WAIT', delay_seconds=0)
    assert store.claim()['id'] == j1['id']  # attempt 2
    assert store.requeue_for_retry(j1['id'], 'waiting_resource', 'RAM low', 'RESOURCE_WAIT', delay_seconds=0) == 'waiting_resource'
    assert store.claim()['id'] == j1['id']  # attempt 3 (max_attempts=3)
    status_final = store.requeue_for_retry(j1['id'], 'waiting_resource', 'RAM low', 'RESOURCE_WAIT', delay_seconds=0)
    assert status_final == 'failed'
    row = store.job('alice', j1['id'])
    assert row['status'] == 'failed'
    assert row['error_code'] == 'RESOURCE_WAIT'


# ---------------------------------------------------------------------------
# SF-005: Persistent cancellation survives worker restart
# ---------------------------------------------------------------------------
def test_sf005_cancellation_persists_across_worker_restart(tmp_path):
    store = Store(tmp_path)
    j_queued = store.submit('alice', 'script', {})
    cancelled_q = store.cancel_job('alice', j_queued['id'])
    assert cancelled_q['status'] == 'cancelled'
    assert cancelled_q['cancel_requested'] == 1

    j_run_cancel = store.submit('alice', 'render', {})
    j_run_crash = store.submit('alice', 'render', {})
    assert store.claim()['id'] == j_run_cancel['id']
    assert store.claim()['id'] == j_run_crash['id']

    # User cancels j_run_cancel while running
    req_cancel = store.cancel_job('alice', j_run_cancel['id'])
    assert req_cancel['status'] == 'cancel_requested'
    assert store.is_cancelled(j_run_cancel['id']) is True

    # Simulate worker crash & restart recovery
    store.recover_interrupted_jobs()

    # Cancelled running job MUST become terminal 'cancelled' and NEVER be claimed again
    after_cancel = store.job('alice', j_run_cancel['id'])
    assert after_cancel['status'] == 'cancelled'

    # Truly crashed running job MUST be recovered to 'queued' and claimable
    after_crash = store.job('alice', j_run_crash['id'])
    assert after_crash['status'] == 'queued'
    claimed = store.claim()
    assert claimed is not None and claimed['id'] == j_run_crash['id']


# ---------------------------------------------------------------------------
# SF-006: Local-first security boundary (non-loopback guard & path traversal)
# ---------------------------------------------------------------------------
def test_sf006_security_boundary_loopback_and_path_traversal(tmp_path, monkeypatch):
    from studio import config

    monkeypatch.setenv('STUDIO_HOST', '0.0.0.0')
    monkeypatch.delenv('STUDIO_ALLOW_REMOTE', raising=False)
    with pytest.raises(ValueError, match='STUDIO_ALLOW_REMOTE'):
        config.validate_bind_host()

    monkeypatch.setenv('STUDIO_ALLOW_REMOTE', '1')
    assert config.validate_bind_host() == '0.0.0.0'

    async def owner(_request):
        return 'alice'

    api, store = router(tmp_path, owner)
    app = FastAPI()
    app.include_router(api)
    client = TestClient(app)

    job = store.submit('alice', 'render', {})
    secret = tmp_path / 'secret.txt'
    secret.write_text('top-secret', encoding='utf-8')
    resp = client.get(f'/api/studio/jobs/{job["id"]}/files/../../secret.txt')
    assert resp.status_code in (400, 404)
