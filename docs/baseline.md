# ShortsFlow — Baseline Record (`SF-000`)

**Recorded at:** 2026-12-02  
**Baseline HEAD:** `4efd46fb176761d6ad77714f9e6627829d59fb2b` (`main`)

---

## 1. Environment Inventory

| Component | Measured Baseline Value |
|---|---|
| **OS** | Windows (PowerShell) |
| **Python** | `3.11.15` (`.venv`) |
| **Node.js / npm** | `v24.11.1` / `10.8.2` |
| **FFmpeg** | `8.1.1-full_build-www.gyan.dev` |
| **GPU** | `NVIDIA GeForce RTX 5060` (`8151 MiB VRAM`, Driver `610.88`) |
| **SQLite `journal_mode`** *(pre-M1)* | `delete` *(mismatch vs README WAL claim — tracked in `SF-001`)* |
| **SQLite `user_version`** *(pre-M1)* | `0` *(no schema migrations yet — tracked in `SF-001`)* |
| **CI Workflows** *(pre-M1)* | None (`.github/` absent — tracked in `SF-009` / `SF-403`) |

---

## 2. Test & Build Baseline (`HEAD 4efd46fb`)

- **Backend tests (`pytest -v`):** `23 passed` (`tests/test_llm_media.py` + `tests/test_studio.py`).
- **Frontend build (`cd frontend && npm run build`):** Vite 4.5.14 production bundle succeeds (`dist/`).
- **GPU Benchmark (`benchmarks/workloads/`):** `not run` at baseline checkpoint (will be executed and recorded with raw manifests in M4/M5).

---

## 3. Repository Hygiene & Backup Procedure

- **Excluded from Git (`.gitignore`):** `data/`, `models/`, `.env`, `frontend/dist/`, `frontend/node_modules/`, `.pytest_cache/`, `__pycache__/`.
- **Safe Online SQLite Backup (WAL-safe):**
  ```python
  from pathlib import Path
  from studio.store import Store

  store = Store(Path("data"))
  store.backup_to(Path("data/backups/studio-backup.sqlite3"))
  ```
- **Restore Procedure:** Stop ShortsFlow (`studio.app` and `studio.worker`), remove `-wal` / `-shm` sidecar files if present, copy the backup file over `data/studio.sqlite3`, and restart ShortsFlow.

---

## 4. Critical Smoke Test Checklist

1. Create a Series and inherit Series Bible into a new Episode.
2. Edit scene dialogue/prompts, verify revision increment and optimistic conflict (`409`) on stale revision.
3. Run single-scene stage (`scene_audio`, `scene_first`, `scene_clip`) and full `render` job.
4. Cancel a `queued` job and a `running` job; verify cancellation persists across worker restart.
5. Retry a failed job; verify bounded retry policy and non-starvation on `ResourceWait`.
6. Export `.zip` bundle (`final.mp4`, `captions.srt`, `stages.json`) and verify SSE queue stream.
