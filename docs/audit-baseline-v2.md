# ShortsFlow & GPUFlow — Audit Baseline Record (v2)

**Recorded at:** 2026-12-02  
**ShortsFlow HEAD:** `493d649faff9cfcd4264424db5d4f399cb41b354` (`main` → branch `feat/gpuflow-integration`)  
**GPUFlow HEAD:** `4cddd37ede9472a8e66f9c3eae012ced24ea505e` (`main` / `v0.1.0` → branch `feat/v2-hardening`)

## Pre-Sprint Verification Matrix

| Check | Status | Notes |
|---|---|---|
| ShortsFlow `data/studio.sqlite3` online backup | Verified | WAL-safe copy saved locally to `data/backups/pre-v2-audit.sqlite3` (gitignored) |
| ShortsFlow `pytest -v` (pre-v2) | 36 passed | Includes GPU-free E2E demo; does **not** yet exercise `gpuflow.ExecutionRunner` in `pipeline.render()` (`AUD-X-001`) |
| GPUFlow `pytest -v` (pre-v2) | 2 passed | Mock-only tests; does **not** yet cover eviction admission, double-count prevention, commit-before-complete, or real dataflow (`AUD-GF-001..015`) |
| Clean external-venv `.whl` install test | Not verified at baseline | Added in M3 (`AUD-GF-016`) |
| Real RTX 5060 comparative 3-policy benchmark | `not run` | Scheduled for M6 after real GPUFlow integration in M4 |
