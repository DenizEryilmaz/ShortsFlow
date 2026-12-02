"""Real GPUFlow orchestration layer for ShortsFlow episode rendering (AUD-X-001, AUD-GF-013).

Builds a validated ``gpuflow.TaskGraph`` for every episode render and executes all
scene stages (audio -> first_frame -> [last_frame] -> clip) through ``gpuflow.ExecutionRunner``
using domain-configured scheduler policies while always preserving original scene timeline order.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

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
    SchedulerPolicy,
    SequentialPolicy,
    StageBatchingPolicy,
    TaskGraph,
    TaskResult,
    TaskSpec,
    TelemetryRecorder,
    file_sha256,
)

from . import config, providers
from .json_utils import write_json_atomic
from .metrics import GLOBAL_METRICS_SINK

SHORTSFLOW_STAGE_RANK: dict[str, int] = {
    "audio": 0,
    "first_frame": 1,
    "last_frame": 2,
    "clip": 3,
}

SHORTSFLOW_ENGINE_RANK: dict[str, int] = {
    "tts": 0,
    "image": 1,
    "still-motion": 2,
    "lipsync": 3,
    "ltxv-distilled": 4,
    "freevideo-h3": 5,
}

# Conservative VRAM estimates reflecting quantized/offloaded local execution on 8 GB GPUs.
MODEL_VRAM_PROFILES: dict[str, tuple[int, int]] = {
    "flux2-klein-4b": (3600, 400),
    "qwen-image-21": (4200, 400),
    "lipsync": (2200, 300),
    "ltxv-distilled": (4000, 400),
    "freevideo-h3": (4200, 400),
    "still-motion": (0, 0),
    "tts": (0, 0),
}

COMFY_ENGINES = {"image", "ltxv-distilled", "freevideo-h3"}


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


def _spec_for_engine(engine: str, model: str, *, cached_asset_present: bool = False) -> ResourceSpec:
    if cached_asset_present:
        return ResourceSpec(vram_mb=0, ram_mb=256, device="cpu")
    if engine in ("tts", "still-motion"):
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
) -> TaskGraph:
    """Build a validated GPUFlow TaskGraph covering audio, keyframes, and clips for all scenes."""
    tasks: list[TaskSpec] = []
    image_model = str(settings.get("image") or "flux2-klein-4b")
    default_voice = str(settings.get("voice") or "tr_TR-dfki-medium")

    for index, scene in enumerate(scenes, 1):
        stem = f"scene-{index:02d}"
        speaker = characters.get(scene.get("speaker_id", ""), {}).get("data", {})
        voice_id = str(speaker.get("voice") or default_voice)
        shot_engine = resolve_shot_engine_fn(scene, settings, snapshot)
        needs_last = shot_engine in ("ltxv-distilled", "freevideo-h3") and bool((scene.get("end_prompt") or "").strip())

        audio_id = f"{stem}_audio"
        first_id = f"{stem}_first"
        last_id = f"{stem}_last"
        clip_id = f"{stem}_clip"

        tasks.append(TaskSpec(
            id=audio_id,
            engine="tts",
            model=voice_id,
            stage="audio",
            resources=_spec_for_engine("tts", voice_id, cached_asset_present=bool(scene.get("audio_asset"))),
            timeline_index=index,
            estimated_load_sec=0.5,
            payload={"scene_index": index, "scene_id": scene["id"], "stem": stem, "stage": "audio"},
        ))

        tasks.append(TaskSpec(
            id=first_id,
            engine="image",
            model=image_model,
            stage="first_frame",
            depends_on=(audio_id,),
            resources=_spec_for_engine("image", image_model, cached_asset_present=bool(scene.get("first_asset"))),
            timeline_index=index,
            estimated_load_sec=6.0,
            payload={"scene_index": index, "scene_id": scene["id"], "stem": stem, "stage": "first_frame"},
        ))

        clip_dep = first_id
        if needs_last:
            tasks.append(TaskSpec(
                id=last_id,
                engine="image",
                model=image_model,
                stage="last_frame",
                depends_on=(first_id,),
                resources=_spec_for_engine("image", image_model, cached_asset_present=bool(scene.get("last_asset"))),
                timeline_index=index,
                estimated_load_sec=6.0,
                payload={"scene_index": index, "scene_id": scene["id"], "stem": stem, "stage": "last_frame"},
            ))
            clip_dep = last_id

        tasks.append(TaskSpec(
            id=clip_id,
            engine=shot_engine,
            model=shot_engine,
            stage="clip",
            depends_on=(clip_dep,),
            resources=_spec_for_engine(shot_engine, shot_engine, cached_asset_present=bool(scene.get("clip_asset"))),
            timeline_index=index,
            estimated_load_sec=0.2 if shot_engine == "still-motion" else 8.0,
            payload={
                "scene_index": index,
                "scene_id": scene["id"],
                "stem": stem,
                "stage": "clip",
                "shot_engine": shot_engine,
            },
        ))

    return TaskGraph(tasks)


@dataclass
class EpisodeExecutionState:
    """Shared mutable episode state manipulated exclusively by ShortsFlowEngineAdapter."""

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
    # Callbacks into existing studio.pipeline producers (avoids duplicating any media logic)
    produce_audio: Callable[..., tuple[Path, float, str, str]]
    prepare_prompts: Callable[..., tuple[str, str, list[Path], dict[str, Any]]]
    produce_first: Callable[..., tuple[Path, str]]
    produce_last: Callable[..., tuple[Path | None, str]]
    produce_clip: Callable[..., tuple[Path, str]]
    # Runtime artifacts collected across stages
    prepared: dict[int, dict[str, Any]] = field(default_factory=dict)
    timings_by_index: dict[int, dict[str, Any]] = field(default_factory=dict)


class ShortsFlowEngineAdapter:
    """GPUFlow EngineAdapter delegating to ShortsFlow's proven stage producers."""

    def __init__(self, name: str, state: EpisodeExecutionState, *, demo_mode: bool = False):
        self.name = name
        self.state = state
        self.demo_mode = demo_mode
        self.loaded_models: set[str] = set()

    def health(self) -> bool:
        return True

    def capabilities(self) -> set[str]:
        return {"load", "unload", "execute", "cancel"}

    def estimate_resources(self, task: TaskSpec) -> ResourceSpec:
        return task.resources

    def load(self, model: str) -> float:
        self.loaded_models.add(model)
        return 0.0

    def unload(self, model: str) -> float:
        t0 = time.monotonic()
        self.loaded_models.discard(model)
        if not self.demo_mode and self.name in COMFY_ENGINES:
            try:
                providers.unload_comfy()
            except Exception:
                pass
        return time.monotonic() - t0

    def cancel(self, task_id: str) -> None:
        if not self.demo_mode and self.name in COMFY_ENGINES:
            try:
                providers.interrupt_comfy()
            except Exception:
                pass

    def execute(self, task: TaskSpec, context: ExecutionContext | None = None) -> TaskResult:
        st = self.state
        payload = task.payload_copy()
        index = int(payload["scene_index"])
        stem = str(payload["stem"])
        stage = str(payload["stage"])
        scene = st.scenes_by_index[index]

        if stage == "audio":
            st.log(f"Faz 1/3 · Ses & prompt · Sahne {index}/{st.total_scenes} · {scene['title']}")
            audio_path, spoken, voice_id, audio_id = st.produce_audio(
                st.store, st.job, st.project, scene, st.characters, st.voices, stem, st.assets, st.snapshot, st.log
            )
            scene["audio_asset"] = audio_id
            prompt, motion_prompt, references, scene = st.prepare_prompts(
                st.store, st.project, scene, st.characters, log=st.log
            )
            st.scenes_by_index[index] = scene
            write_json_atomic(
                str(st.output / f"{stem}.prompts.json"),
                dict(
                    image=prompt,
                    negative=scene["negative_prompt"],
                    motion=motion_prompt,
                    last=scene["end_prompt"],
                    voice=voice_id,
                    narration=scene["narration"],
                ),
                ensure_ascii=False,
                indent=2,
            )
            st.prepared[index] = {
                "index": index,
                "stem": stem,
                "scene": scene,
                "spoken": spoken,
                "prompt": prompt,
                "motion_prompt": motion_prompt,
                "references": references,
                "first": None,
                "last": None,
            }
            return TaskResult(
                task_id=task.id,
                metadata={"scene_index": index, "spoken": spoken, "audio_asset": audio_id, "voice_id": voice_id},
                artifacts={"audio": ArtifactRef(path=str(audio_path), sha256=file_sha256(audio_path), media_type="audio/wav")},
                producer_model=f"{task.engine}:{task.model}",
            )

        item = st.prepared[index]
        if stage == "first_frame":
            st.log(f"Faz 2/3 · İlk kare · Sahne {index}/{st.total_scenes} · {scene['title']}")
            first_path, first_asset = st.produce_first(
                st.store, st.job, st.project, scene, index, item["prompt"], item["references"], stem, st.assets, st.snapshot, st.log
            )
            item["first"] = first_path
            return TaskResult(
                task_id=task.id,
                metadata={"scene_index": index, "first_asset": first_asset},
                artifacts={"first": ArtifactRef(path=str(first_path), sha256=file_sha256(first_path), media_type="image/png")},
                producer_model=f"{task.engine}:{task.model}",
            )

        if stage == "last_frame":
            st.log(f"Faz 2/3 · Son kare · Sahne {index}/{st.total_scenes} · {scene['title']}")
            last_path, last_asset = st.produce_last(
                st.store, st.job, st.project, scene, index, item["first"], stem, st.assets, st.snapshot, st.log
            )
            item["last"] = last_path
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
            shot_engine = str(payload.get("shot_engine") or task.engine)
            st.log(f"Faz 3/3 · Video klip ({shot_engine}) · Sahne {index}/{st.total_scenes} · {scene['title']}")
            video_path, clip_asset = st.produce_clip(
                st.store,
                st.job,
                st.project,
                scene,
                index,
                item["first"],
                item["last"],
                item["motion_prompt"],
                item["references"],
                stem,
                st.assets,
                st.output,
                st.snapshot,
                st.log,
                unload_before=False,  # Managed by GPUFlow ExecutionRunner on model switches!
            )
            source_dur = providers.movie_duration(video_path)
            st.timings_by_index[index] = dict(
                stem=stem,
                duration=scene["duration"],
                spoken=item["spoken"],
                narration=scene["narration"],
                caption=scene["caption"],
                source_duration=source_dur,
            )
            ordered_so_far = [st.timings_by_index[k] for k in sorted(st.timings_by_index)]
            write_json_atomic(str(st.output / "stages.json"), ordered_so_far, ensure_ascii=False, indent=2)
            return TaskResult(
                task_id=task.id,
                metadata={
                    "scene_index": index,
                    "clip_asset": clip_asset,
                    "source_duration": source_dur,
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
    """Execute an entire ShortsFlow episode through ``gpuflow.ExecutionRunner``.

    Returns ``(timings_in_original_scene_order, execution_report)``.
    """
    cfg = config.get_config()
    policy = select_policy(policy_name or cfg.scheduler_policy)
    graph = build_episode_graph(scenes, state.project["settings"], state.characters, state.snapshot, resolve_shot_engine_fn)

    probe = MockResourceProbe(total_vram_mb=8192, free_vram_mb=7200) if cfg.demo_mode else AutoSystemProbe()
    resources = ResourceManager(probe, vram_safety_margin_mb=512, ram_safety_margin_mb=512)

    engine_names = sorted({t.engine for t in graph.tasks()})
    engines = {
        name: ShortsFlowEngineAdapter(name, state, demo_mode=cfg.demo_mode)
        for name in engine_names
    }

    telemetry = TelemetryRecorder(
        state.output / "telemetry.jsonl",
        extra_sinks=[GLOBAL_METRICS_SINK],
    )
    runner = ExecutionRunner(
        engines=engines,
        policy=policy,
        resources=resources,
        telemetry=telemetry,
        job_id=str(state.job["id"]),
    )

    state.log(f"GPUFlow orkestratörü başlatıldı · politika={policy.name} · görev={len(graph.tasks())}")
    report = runner.run(graph, cancel_check=lambda: state.store.is_cancelled(state.job["id"]))

    if report.status == "cancelled":
        raise RuntimeError("Üretim kullanıcı tarafından iptal edildi.")
    if report.status != "completed":
        first_err = next(iter(report.failed_tasks.values()), "GPUFlow görev yürütmesi başarısız oldu.")
        raise RuntimeError(first_err)

    timings = [state.timings_by_index[idx] for idx in range(1, len(scenes) + 1)]
    return timings, report
