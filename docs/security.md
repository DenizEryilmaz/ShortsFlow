# ShortsFlow Security Model & Local-First Boundary (`SF-006`)

## Deployment Assumption
ShortsFlow is designed as a **single-user, local-first desktop studio** bound to loopback (`127.0.0.1:8010`) by default.

- **No Built-In Authentication:** The `owner='local'` field in SQLite provides logical scoping for tests and future extension, **not** multi-user authentication or authorization.
- **Loopback Guard:** Binding to a non-loopback address (`STUDIO_HOST=0.0.0.0` or LAN IP) is rejected at startup unless `STUDIO_ALLOW_REMOTE=1` is explicitly set. Never expose ShortsFlow directly to the public internet without an authenticating reverse proxy.

## Input, Path & Subprocess Controls
- **Path Traversal Prevention:** All asset reads (`/api/studio/assets/{id}`), job file downloads (`/api/studio/jobs/{id}/files/{path}`), and `.zip` exports resolve canonical paths and assert `path.is_relative_to(base_dir)` before serving.
- **Upload Bounds:** Image uploads are capped at `20 MB` and `16 megapixels` and re-encoded via Pillow; audio uploads are capped at `30 MB`, extension-allowlisted, and transcoded via FFmpeg.
- **No Shell Execution:** External tools (`ffmpeg`, `piper`, `freevideo`, `STUDIO_LIPSYNC_CMD`) are invoked with argument lists (`shell=False`), never interpolated into a shell string.
- **External Lip-Sync / TTS Commands:** `STUDIO_LIPSYNC_CMD` and `STUDIO_PIPER_BIN` are operator-configured environment variables, never user-supplied request inputs.
- **Secret Hygiene:** `StudioConfig.redacted_dict()` masks `LLM_API_KEY` / `STUDIO_LLM_API_KEY` from logs and telemetry.
