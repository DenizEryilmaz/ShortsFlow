"""Real GPUFlow orchestration layer for ShortsFlow episode rendering (AUD-X-001, V3-SF-01..06).

Builds a validated ``gpuflow.TaskGraph`` for every episode render with explicit data
dependencies (audio -> prompt -> first_frame -> [last_frame] -> clip), verified asset
provenance, restart-safe GPUFlow checkpoints, real engine lifecycle management, typed
failure propagation, and cross-process SQLite Prometheus telemetry.
"""
from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import httpx

from gpuflow import (
    ArtifactRef,
    AutoSystemProbe,
    ExecutionContext,
    ExecutionReport,
    ExecutionRunner,
    MockResourceProbe,
    ResourceAwarePolicy,
    ResourceManager,
    ResourceSpec,
    ResourceUnavailableError,
    SchedulerPolicy,
    SequentialPolicy,
    StageBatchingPolicy,
    StageCheckpointStore,
    TaskCancelledError,
    TaskGraph,
    TaskResult,
    TaskSpec,
    TelemetryRecorder,
    file_sha256,
)

from . import config, pipeline, providers
from .json_utils import write_json_atomic
from .metrics import GLOBAL_METRICS_SINK, SQLiteMetricsSink

SHORTSFLOW_STAGE_RANK: dict[str, int] = {
    "audio": 0,
    "prompt": 1,
    "first_frame": 2,
    "last_frame": 3,
    "clip": 4,
}

SHORTSFLOW_ENGINE_RANK: dict[str, int] = {
    "tts": 0,
    "llm": 1,
    "image": 2,
    "still-motion": 3,
    "lipsync": 4,
    "ltxv-distilled": 5,
    "freevideo-h3": 6,
}

# Conservative VRAM estimates reflecting quantized/offloaded local execution on 8 GB GPUs.
MODEL_VRAM_PROFILES: dict[str, tuple[int, int]] = {
    "flux2-klein-4b": (3600, 400),
    "qwen-image-21": (4200, 400),
    "lipsync": (2200, 300),
    "ltxv-distilled": (4000, 400),
    "freevideo-h3": (4200, 400),
    "llm": (4200, 400),
    "still-motion": (0, 0),
    "tts": (0, 0),
}

# Explicit lifecycle semantics per engine (V3-SF-01, V3-SF-02):
# - ComfyUI hosts image + ltxv-distilled (lazy loaded inside HTTP server; unloaded via POST /free).
# - FreeVideo H3 runs as an ephemeral CLI subprocess (releases VRAM on exit; NOT ComfyUI).
# - Ollama LLM runs lazily and unloads via release_script_model().
# - Lip-sync daemon runs lazily (when warm server URL is active) and unloads via POST /unload.
COMFY_ENGINES = {"image", "ltxv-distilled"}
EPHEMERAL_ENGINES = {"tts", "still-motion", "freevideo-h3"}


def select_policy(policy_name: str | None = None) -> SchedulerPolicy:
    """Resolve a GPUFlow scheduler policy by name."""
    name = (policy_name or config.get_config().scheduler_policy or "stage_batching").strip().lower()
    if name == "sequential":
        return SequentialPolicy()
    if name == "resource_aware":
        return ResourceAwarePolicy()
    if name == "stage_batching":
        return StageBatchingPolicy(
            stage_rank=SHORTSFLOW_STAGE_RANK,
            engine_rank=SHORTSFLOW_ENGINE_RANK,
        )
    raise ValueError(f"Desteklenmeyen zamanlayıcı politikası: '{name}'")


def _needs_llm_translation(scene: dict[str, Any]) -> bool:
    """Return True when scene prompts contain non-ASCII text that triggers LLM translation."""
    for key in ("visual_prompt", "end_prompt", "motion_prompt"):
        text = (scene.get(key) or "").strip()
        if text and any(ord(ch) > 127 for ch in text):
            return True
    return False


def _spec_for_engine(engine: str, model: str, *, verified_reuse: bool = False) -> ResourceSpec:
    if verified_reuse or engine in ("tts", "still-motion"):
        return ResourceSpec(vram_mb=0, ram_mb=256, device="cpu")
    model_vram, ws_vram = MODEL_VRAM_PROFILES.get(model, MODEL_VRAM_PROFILES.get(engine, (3600, 400)))
    if model_vram == 0 and ws_vram == 0:
        return ResourceSpec(vram_mb=0, ram_mb=256, device="cpu")
    return ResourceSpec(model_vram_mb=model_vram, workspace_vram_mb=ws_vram, ram_mb=512, device="cuda")


def build_episode_graph(
    scenes: list[dict[str, Any]],
    settings: dict[str, Any],
    characters: dict[str, Any],
    snapshot: dict[str, Any],
    resolve_shot_engine_fn: Callable[[dict[str, Any], dict[str, Any], dict[str, Any] | None], str],
    *,
    store: Any = None,
    owner: str = "",
    validate_media_fn: Callable[[Path], bool] | None = None,
    demo_mode: bool = False,
    style: str = "",
) -> TaskGraph:
    """Build a validated GPUFlow TaskGraph with explicit data dependencies and verified reuse (V3-SF-02..04)."""
    tasks: list[TaskSpec] = []
    image_model = str(settings.get("image") or "flux2-klein-4b")
    script_model = str(settings.get("script") or "qwen3-vl:8b-instruct")
    default_voice = str(settings.get("voice") or "tr_TR-dfki-medium")
    model_records = {row['id']: row for row in snapshot.get('models', [])}

    for index, scene in enumerate(scenes, 1):
        stem = f"scene-{index:02d}"
        speaker = characters.get(scene.get("speaker_id", ""), {}).get("data", {})
        voice_id = str(speaker.get("voice") or default_voice)
        shot_engine = resolve_shot_engine_fn(scene, settings, snapshot)
        needs_last = shot_engine in ("ltxv-distilled", "freevideo-h3") and bool((scene.get("end_prompt") or "").strip())

        reuse = {}
        if store is not None:
            for role, ext in (("audio", "wav"), ("first", "png"), ("last", "png"), ("clip", "mp4")):
                asset_id = scene.get(f"{role}_asset", "")
                verified = pipeline.verified_scene_asset(store, owner, asset_id, ext, validate_media_fn=validate_media_fn)
                if verified:
                    reuse[role] = {"id": asset_id, "sha256": verified[1]}
        ingredients = [characters[cid]["data"] for cid in scene.get("character_ids", []) if cid in characters]
        reference_digests = {}
        if store is not None:
            for item in ingredients:
                for reference in item.get("references", [])[:1]:
                    try:
                        reference_digests[reference] = pipeline.digest(pipeline.artifact(store.root, reference))
                    except (OSError, ValueError):
                        reference_digests[reference] = "missing"
        translate = settings.get("auto_translate_prompts", True)
        image_inputs = {key: settings.get(key) for key in ("width", "height", "seed")}
        image_inputs["scene_seed"] = scene.get("seed")

        audio_id = f"{stem}_audio"
        prompt_id = f"{stem}_prompt"
        first_id = f"{stem}_first"
        last_id = f"{stem}_last"
        clip_id = f"{stem}_clip"

        # 1. Audio stage (CPU TTS only — zero hidden LLM/GPU calls)
        tasks.append(TaskSpec(
            id=audio_id,
            engine="tts",
            model=voice_id,
            stage="audio",
            resources=_spec_for_engine("tts", voice_id),
            timeline_index=index,
            estimated_load_sec=0.5,
            adapter_version="2",
            payload={
                "scene_index": index,
                "scene_id": scene["id"],
                "stem": stem,
                "stage": "audio",
                "narration": scene.get("narration", ""),
                "caption": scene.get("caption", ""),
                "duration": scene.get("duration"),
                "voice_id": voice_id,
                "model": model_records.get(voice_id),
                "reuse": reuse.get("audio"),
            },
        ))

        # 2. Explicit Prompt / Translation stage (V3-SF-02)
        needs_gpu_llm = not demo_mode and translate and (
            _needs_llm_translation(scene)
            or any(pipeline._needs_english_translation(item.get("description", "")) for item in ingredients)
        )
        prompt_spec = (
            _spec_for_engine("llm", script_model, verified_reuse=False)
            if needs_gpu_llm
            else ResourceSpec(vram_mb=0, ram_mb=256, device="cpu")
        )
        tasks.append(TaskSpec(
            id=prompt_id,
            engine="llm",
            model=script_model,
            stage="prompt",
            depends_on=(audio_id,),
            resources=prompt_spec,
            timeline_index=index,
            estimated_load_sec=6.0 if needs_gpu_llm else 0.0,
            adapter_version="2",
            input_fingerprints=reference_digests,
            payload={
                "scene_index": index,
                "scene_id": scene["id"],
                "stem": stem,
                "stage": "prompt",
                "visual_prompt": scene.get("visual_prompt", ""),
                "end_prompt": scene.get("end_prompt", ""),
                "motion_prompt": scene.get("motion_prompt", ""),
                "negative_prompt": scene.get("negative_prompt", ""),
                "shot_size": scene.get("shot_size", ""),
                "camera_move": scene.get("camera_move", ""),
                "style": style,
                "ingredients": ingredients,
                "translate": translate,
                "model": model_records.get(script_model),
            },
        ))

        # 3. First Keyframe stage
        tasks.append(TaskSpec(
            id=first_id,
            engine="image",
            model=image_model,
            stage="first_frame",
            depends_on=(prompt_id,),
            resources=_spec_for_engine("image", image_model, verified_reuse="first" in reuse),
            timeline_index=index,
            estimated_load_sec=6.0,
            adapter_version="2",
            payload={
                "scene_index": index,
                "scene_id": scene["id"],
                "stem": stem,
                "stage": "first_frame",
                "image_model": image_model,
                "settings": image_inputs,
                "model": model_records.get(image_model),
                "reuse": reuse.get("first"),
            },
        ))

        # 4. Optional Last Keyframe stage
        clip_deps: list[str] = [audio_id, prompt_id, first_id]
        if needs_last:
            tasks.append(TaskSpec(
                id=last_id,
                engine="image",
                model=image_model,
                stage="last_frame",
                depends_on=(prompt_id, first_id),
                resources=_spec_for_engine("image", image_model, verified_reuse="last" in reuse),
                timeline_index=index,
                estimated_load_sec=6.0,
                adapter_version="2",
                payload={
                    "scene_index": index,
                    "scene_id": scene["id"],
                    "stem": stem,
                    "stage": "last_frame",
                    "image_model": image_model,
                    "settings": image_inputs,
                    "model": model_records.get(image_model),
                    "reuse": reuse.get("last"),
                },
            ))
            clip_deps.append(last_id)

        # 5. Video Clip stage — depends explicitly on audio, prompt, first, and optional last (V3-SF-04)
        tasks.append(TaskSpec(
            id=clip_id,
            engine=shot_engine,
            model=shot_engine,
            stage="clip",
            depends_on=tuple(clip_deps),
            resources=_spec_for_engine(shot_engine, shot_engine, verified_reuse="clip" in reuse),
            timeline_index=index,
            estimated_load_sec=0.2 if shot_engine == "still-motion" else 8.0,
            adapter_version="2",
            payload={
                "scene_index": index,
                "scene_id": scene["id"],
                "stem": stem,
                "stage": "clip",
                "shot_engine": shot_engine,
                "settings": {**image_inputs, "camera_move": scene.get("camera_move"), "fps": settings.get("fps")},
                "model": model_records.get(shot_engine),
                "reuse": reuse.get("clip"),
            },
        ))

    return TaskGraph(tasks)


@dataclass
class EpisodeExecutionState:
    """Immutable references and callbacks for ShortsFlow episode execution (zero mutable stage coupling)."""

    store: Any
    job: dict[str, Any]
    project: dict[str, Any]
    scenes_by_index: dict[int, dict[str, Any]]
    characters: dict[str, Any]
    voices: dict[str, Any]
    assets: Path
    output: Path
    snapshot: dict[str, Any]
    log: Callable[[str], None]
    total_scenes: int
    produce_audio: Callable[..., tuple[Path, float, str, str]]
    prepare_prompts: Callable[..., tuple[str, str, list[Path], dict[str, Any]]]
    produce_first: Callable[..., tuple[Path, str]]
    produce_last: Callable[..., tuple[Path | None, str]]
    produce_clip: Callable[..., tuple[Path, str]]
    validate_media: Callable[[Path], bool] | None = None


class ShortsFlowEngineAdapter:
    """GPUFlow EngineAdapter with explicit engine lifecycle, real unload, and pure parent_results dataflow."""

    def __init__(self, name: str, state: EpisodeExecutionState, *, demo_mode: bool = False):
        self.name = name
        self.state = state
        self.demo_mode = demo_mode
        external_cli = name == "lipsync" and os.getenv("STUDIO_LIPSYNC_MANAGE_MEMORY") != "1"
        self.lifecycle_mode = "ephemeral" if name in EPHEMERAL_ENGINES or external_cli else "lazy"
        self.loaded_models: set[str] = set()

    def health(self) -> bool:
        if self.demo_mode:
            return True
        if self.name == "still-motion":
            return shutil.which("ffmpeg") is not None
        if self.name in COMFY_ENGINES:
            try:
                providers.comfy("queue")
                return True
            except Exception:
                return False
        if self.name == "freevideo-h3":
            return (providers.FREEVIDEO / "freevideo_engine" / "managed.py").is_file()
        return True

    def health_for_task(self, task: TaskSpec) -> bool:
        if not self.demo_mode and self.name == "llm" and task.resources.effective_load_peak_vram_mb:
            try:
                cfg = config.get_config()
                response = httpx.get(f"{cfg.llm_base_url.rstrip('/')}/models",
                                     headers={"Authorization": f"Bearer {cfg.llm_api_key}"}, timeout=5)
                response.raise_for_status()
            except httpx.HTTPError:
                return False
        if self.name in COMFY_ENGINES | {"freevideo-h3"} and task.payload_copy().get("reuse"):
            return True
        return self.health()

    def capabilities(self) -> set[str]:
        return {"load", "unload", "execute"}

    def estimate_resources(self, task: TaskSpec) -> ResourceSpec:
        return task.resources

    def load(self, model: str) -> float:
        self.loaded_models.add(model)
        return 0.0

    def unload(self, model: str) -> float | None:
        """Execute real per-engine VRAM release without swallowing failures (V3-SF-01)."""
        t0 = time.monotonic()
        self.loaded_models.discard(model)
        if self.demo_mode or self.lifecycle_mode == "ephemeral":
            return time.monotonic() - t0
        if self.name in COMFY_ENGINES:
            if not providers.unload_comfy():
                return None
        elif self.name == "lipsync":
            if not providers.unload_lipsync_server(strict=True):
                return None
        elif self.name == "llm":
            if not providers.release_script_model(model, strict=True):
                return None
        return time.monotonic() - t0

    def cancel(self, task_id: str) -> None:
        # The provider owns the ComfyUI prompt ID and handles cooperative cancellation.
        return None

    def execute(self, task: TaskSpec, context: ExecutionContext | None = None) -> TaskResult:
        try:
            return self._execute_inner(task, context)
        except providers.JobCancelled as exc:
            raise TaskCancelledError(str(exc)) from exc
        except providers.ResourceWait as exc:
            raise ResourceUnavailableError(str(exc), code=exc.code) from exc

    def _execute_inner(self, task: TaskSpec, context: ExecutionContext | None) -> TaskResult:
        st = self.state
        parents = context.parent_results if context else {}
        payload = task.payload_copy()
        index = int(payload["scene_index"])
        stem = str(payload["stem"])
        stage = str(payload["stage"])
        scene = dict(st.scenes_by_index[index])

        if stage == "audio":
            st.log(f"Faz 1/3 · Ses · Sahne {index}/{st.total_scenes} · {scene['title']}")
            audio_path, spoken, voice_id, audio_id = st.produce_audio(
                st.store, st.job, st.project, scene, st.characters, st.voices, stem, st.assets, st.snapshot, st.log
            )
            return TaskResult(
                task_id=task.id,
                metadata={
                    "scene_index": index,
                    "stem": stem,
                    "spoken": float(spoken),
                    "duration": float(scene["duration"]),
                    "audio_asset": audio_id,
                    "voice_id": voice_id,
                    "narration": scene.get("narration", ""),
                    "caption": scene.get("caption", ""),
                },
                artifacts={"audio": ArtifactRef(path=str(audio_path), sha256=file_sha256(audio_path), media_type="audio/wav")},
                producer_model=f"{task.engine}:{task.model}",
            )

        if stage == "prompt":
            audio_res = parents[f"{stem}_audio"]
            audio_meta = audio_res.metadata_copy()
            scene["audio_asset"] = audio_meta.get("audio_asset", "")
            scene["duration"] = float(audio_meta.get("duration", scene["duration"]))
            st.log(f"Faz 1/3 · Prompt · Sahne {index}/{st.total_scenes} · {scene['title']}")
            prompt, motion_prompt, references, translated_scene = st.prepare_prompts(
                st.store, st.project, scene, st.characters, log=st.log, release_translation_model=False
            )
            write_json_atomic(
                str(st.output / f"{stem}.prompts.json"),
                dict(
                    image=prompt,
                    negative=translated_scene["negative_prompt"],
                    motion=motion_prompt,
                    last=translated_scene["end_prompt"],
                    voice=audio_meta.get("voice_id", ""),
                    narration=translated_scene["narration"],
                ),
                ensure_ascii=False,
                indent=2,
            )
            return TaskResult(
                task_id=task.id,
                metadata={
                    "scene_index": index,
                    "stem": stem,
                    "prompt": prompt,
                    "motion_prompt": motion_prompt,
                    "end_prompt": translated_scene.get("end_prompt", ""),
                    "negative_prompt": translated_scene.get("negative_prompt", ""),
                    "references": [str(p) for p in references],
                },
                producer_model=f"{task.engine}:{task.model}",
            )

        if stage == "first_frame":
            prompt_meta = parents[f"{stem}_prompt"].metadata_copy()
            scene["negative_prompt"] = prompt_meta.get("negative_prompt", scene.get("negative_prompt", ""))
            scene["end_prompt"] = prompt_meta.get("end_prompt", scene.get("end_prompt", ""))
            references = [Path(p) for p in prompt_meta.get("references", [])]
            st.log(f"Faz 2/3 · İlk kare · Sahne {index}/{st.total_scenes} · {scene['title']}")
            first_path, first_asset = st.produce_first(
                st.store, st.job, st.project, scene, index, prompt_meta["prompt"], references, stem, st.assets, st.snapshot,
                st.log, reuse_digest=(payload.get("reuse") or {}).get("sha256"),
            )
            return TaskResult(
                task_id=task.id,
                metadata={"scene_index": index, "first_asset": first_asset},
                artifacts={"first": ArtifactRef(path=str(first_path), sha256=file_sha256(first_path), media_type="image/png")},
                producer_model=f"{task.engine}:{task.model}",
            )

        if stage == "last_frame":
            prompt_meta = parents[f"{stem}_prompt"].metadata_copy()
            first_path = Path(parents[f"{stem}_first"].artifacts["first"].path)
            scene["negative_prompt"] = prompt_meta.get("negative_prompt", scene.get("negative_prompt", ""))
            scene["end_prompt"] = prompt_meta.get("end_prompt", scene.get("end_prompt", ""))
            st.log(f"Faz 2/3 · Son kare · Sahne {index}/{st.total_scenes} · {scene['title']}")
            last_path, last_asset = st.produce_last(
                st.store, st.job, st.project, scene, index, first_path, stem, st.assets, st.snapshot, st.log,
                reuse_digest=(payload.get("reuse") or {}).get("sha256"),
            )
            arts = (
                {"last": ArtifactRef(path=str(last_path), sha256=file_sha256(last_path), media_type="image/png")}
                if last_path and last_path.is_file()
                else {}
            )
            return TaskResult(
                task_id=task.id,
                metadata={"scene_index": index, "last_asset": last_asset},
                artifacts=arts,
                producer_model=f"{task.engine}:{task.model}",
            )

        if stage == "clip":
            audio_meta = parents[f"{stem}_audio"].metadata_copy()
            prompt_meta = parents[f"{stem}_prompt"].metadata_copy()
            first_path = Path(parents[f"{stem}_first"].artifacts["first"].path)
            last_res = parents.get(f"{stem}_last")
            last_path = Path(last_res.artifacts["last"].path) if (last_res and "last" in last_res.artifacts) else None
            references = [Path(p) for p in prompt_meta.get("references", [])]
            scene["audio_asset"] = audio_meta.get("audio_asset", scene.get("audio_asset", ""))
            scene["duration"] = float(audio_meta.get("duration", scene["duration"]))
            shot_engine = str(payload.get("shot_engine") or task.engine)

            st.log(f"Faz 3/3 · Video klip ({shot_engine}) · Sahne {index}/{st.total_scenes} · {scene['title']}")
            video_path, clip_asset = st.produce_clip(
                st.store,
                st.job,
                st.project,
                scene,
                index,
                first_path,
                last_path,
                prompt_meta["motion_prompt"],
                references,
                stem,
                st.assets,
                st.output,
                st.snapshot,
                st.log,
                unload_before=False,
                reuse_digest=(payload.get("reuse") or {}).get("sha256"),
                audio_path=Path(parents[f"{stem}_audio"].artifacts["audio"].path),
            )
            source_dur = providers.movie_duration(video_path)
            return TaskResult(
                task_id=task.id,
                metadata={
                    "scene_index": index,
                    "stem": stem,
                    "duration": float(scene["duration"]),
                    "spoken": float(audio_meta.get("spoken", 0.0)),
                    "narration": audio_meta.get("narration", scene.get("narration", "")),
                    "caption": audio_meta.get("caption", scene.get("caption", "")),
                    "clip_asset": clip_asset,
                    "source_duration": float(source_dur),
                },
                artifacts={"clip": ArtifactRef(path=str(video_path), sha256=file_sha256(video_path), media_type="video/mp4")},
                producer_model=f"{task.engine}:{task.model}",
            )

        raise ValueError(f"Bilinmeyen sahne aşaması: {stage}")


def run_episode_with_gpuflow(
    state: EpisodeExecutionState,
    scenes: list[dict[str, Any]],
    resolve_shot_engine_fn: Callable[[dict[str, Any], dict[str, Any], dict[str, Any] | None], str],
    *,
    policy_name: str | None = None,
) -> tuple[list[dict[str, Any]], ExecutionReport]:
    """Execute an entire ShortsFlow episode through ``gpuflow.ExecutionRunner`` with restart-safe checkpoints.

    Reconstructs ``timings`` purely from ``report.results`` so 100%-cache-hit restarts work identically.
    """
    cfg = config.get_config()
    policy = select_policy(policy_name or cfg.scheduler_policy)
    graph = build_episode_graph(
        scenes,
        state.project["settings"],
        state.characters,
        state.snapshot,
        resolve_shot_engine_fn,
        store=state.store,
        owner=str(state.job["owner"]),
        validate_media_fn=state.validate_media,
        demo_mode=cfg.demo_mode,
        style=state.project.get("style", ""),
    )

    probe = MockResourceProbe(total_vram_mb=8192, free_vram_mb=7200) if cfg.demo_mode else AutoSystemProbe()
    resources = ResourceManager(probe, vram_safety_margin_mb=512, ram_safety_margin_mb=512)

    engine_names = sorted({t.engine for t in graph.tasks()})
    engines = {
        name: ShortsFlowEngineAdapter(name, state, demo_mode=cfg.demo_mode)
        for name in engine_names
    }

    checkpoints = StageCheckpointStore(
        state.output / "checkpoints.json",
        namespace=str(state.job["id"]),
        artifact_root=state.output,
    )
    sqlite_sink = SQLiteMetricsSink(state.store, mode="demo" if cfg.demo_mode else "prod")
    telemetry = TelemetryRecorder(
        state.output / "telemetry.jsonl",
        extra_sinks=[GLOBAL_METRICS_SINK, sqlite_sink],
    )
    runner = ExecutionRunner(
        engines=engines,
        policy=policy,
        resources=resources,
        checkpoints=checkpoints,
        telemetry=telemetry,
        job_id=str(state.job["id"]),
        wait_backoff_sec=0 if cfg.demo_mode else 0.25,
        max_wait_attempts=4,
    )

    state.log(f"GPUFlow orkestratörü başlatıldı · politika={policy.name} · görev={len(graph.tasks())}")
    report = runner.run(graph, cancel_check=lambda: state.store.is_cancelled(state.job["id"]))

    if report.cleanup_errors:
        for cerr in report.cleanup_errors:
            state.log(f"[Uyarı] GPUFlow cleanup hatası: {cerr}")

    if report.status == "cancelled":
        raise providers.JobCancelled("Üretim kullanıcı tarafından iptal edildi.")
    if report.status != "completed":
        failures = list(report.failure_details.values())
        terminal = next((failure for failure in failures if not failure['retryable']), None)
        if terminal is not None:
            raise providers.JobExecutionFailed(terminal['message'], code=terminal['code'])
        if failures:
            failure = failures[0]
            raise providers.ResourceWait(failure['message'], code=failure['code'])
        raise providers.JobExecutionFailed('GPUFlow görev yürütmesi başarısız oldu.', code='GPUFLOW_FAILED')

    # Reconstruct timings purely from verified TaskResult outputs (works even on 100% checkpoint hits!)
    timings: list[dict[str, Any]] = []
    for idx in range(1, len(scenes) + 1):
        clip_res = report.results[f"scene-{idx:02d}_clip"]
        cm = clip_res.metadata_copy()
        timings.append(dict(
            stem=cm["stem"],
            duration=float(cm["duration"]),
            spoken=float(cm["spoken"]),
            narration=cm["narration"],
            caption=cm["caption"],
            source_duration=float(cm["source_duration"]),
        ))
    write_json_atomic(str(state.output / "stages.json"), timings, ensure_ascii=False, indent=2)
    return timings, report
