"""Deterministic GPU-free demo providers for ShortsFlow (SF-401).

Allows anyone (and CI) to run the full ShortsFlow workflow — script, storyboard,
3-phase render, SSE queue, captions, BGM auto-ducking, and export.zip — without
Ollama, ComfyUI, FreeVideo, or a GPU. Clearly labeled as Demo Mode.
"""
from __future__ import annotations

import hashlib
import math
import struct
import wave
from pathlib import Path
from typing import Type

from PIL import Image, ImageDraw
from pydantic import BaseModel

from .schema import (
    CharacterPrompt,
    GeneratedScene,
    GeneratedSceneBlock,
    GeneratedScript,
    Project,
    PublishMetadata,
    Series,
    TranslatedScenePrompts,
    WizardCastProposal,
)


def _seed_int(text: str) -> int:
    return int(hashlib.sha256((text or "demo").encode("utf-8")).hexdigest()[:8], 16)


def demo_generate_json(
    prompt: str,
    schema: Type[BaseModel],
    model: str | None = None,
    on_progress=None,
):
    """Return deterministic, schema-validated demo JSON without calling an external LLM."""
    if on_progress:
        on_progress("Demo modu · deterministik örnek çıktı hazırlanıyor…")

    name = schema.__name__
    if schema is GeneratedScript or name == "GeneratedScript":
        payload = {
            "title": "Demo · The Clockwork Lantern",
            "logline": "A small brass lantern guides a traveler through a misty autumn town (Demo Mode).",
            "continuity_note": "Consistent warm amber lantern glow across cobblestone streets.",
            "recommended_duration": 15,
            "episode_plan": [],
            "scenes": [
                {
                    "title": "Lantern Awakes",
                    "scene_group": "Scene 1 · Workshop",
                    "shot_mode": "camera",
                    "duration": 5,
                    "narration": "At dusk, the tiny brass lantern clicks alive on the workbench.",
                    "caption": "The brass lantern wakes.",
                    "shot_size": "wide",
                    "camera_move": "push",
                    "visual_prompt": "Warm 2D animated workshop with a glowing brass lantern on an oak desk",
                    "end_prompt": "Soft amber light spreading across blueprints and brass gears",
                    "motion_prompt": "Slow smooth push-in toward the glowing lantern",
                    "negative_prompt": "blurry, watermark",
                    "character_ids": [],
                    "speaker_id": "",
                },
                {
                    "title": "Misty Lane",
                    "scene_group": "Scene 1 · Workshop",
                    "shot_mode": "action",
                    "duration": 5,
                    "narration": "Its golden beam cuts softly through the quiet cobblestone fog.",
                    "caption": "Light cuts through fog.",
                    "shot_size": "medium",
                    "camera_move": "pan_right",
                    "visual_prompt": "Misty cobblestone alley lit by warm floating lantern light",
                    "end_prompt": "Shadows retreating along stone arches as mist parts",
                    "motion_prompt": "Smooth pan right following the lantern beam",
                    "negative_prompt": "blurry, watermark",
                    "character_ids": [],
                    "speaker_id": "",
                },
                {
                    "title": "Harbor Horizon",
                    "scene_group": "Scene 1 · Workshop",
                    "shot_mode": "dialogue",
                    "duration": 5,
                    "narration": "Even the smallest spark can guide an entire harbor home.",
                    "caption": "One spark guides home.",
                    "shot_size": "closeup",
                    "camera_move": "pull",
                    "visual_prompt": "Close-up of the glowing brass lantern overlooking calm twilight harbor water",
                    "end_prompt": "Distant harbor lights shimmering in unison across the bay",
                    "motion_prompt": "Gentle pull-back revealing the glowing twilight harbor",
                    "negative_prompt": "blurry, watermark",
                    "character_ids": [],
                    "speaker_id": "",
                },
            ],
        }
    elif schema is GeneratedScene or name == "GeneratedScene":
        payload = {
            "title": "Demo Rewritten Beat",
            "scene_group": "Scene 1",
            "shot_mode": "camera",
            "duration": 5,
            "narration": "A fresh spark illuminates the quiet workshop corner.",
            "caption": "A fresh spark glows.",
            "shot_size": "medium",
            "camera_move": "push",
            "visual_prompt": "Warm amber workshop shelf with gleaming brass clockwork",
            "end_prompt": "Golden reflection dancing across tiny glass gears",
            "motion_prompt": "Gentle push-in across gleaming clockwork",
            "negative_prompt": "blurry, watermark",
            "character_ids": [],
            "speaker_id": "",
        }
    elif schema is GeneratedSceneBlock or name == "GeneratedSceneBlock":
        payload = {
            "scene_group": "Demo Block",
            "shots": [
                {
                    "title": f"Demo Shot {i}",
                    "scene_group": "Demo Block",
                    "shot_mode": "camera" if i == 1 else "dialogue",
                    "duration": 5,
                    "narration": f"Demo beat number {i} advances the story cleanly.",
                    "caption": f"Demo beat {i}.",
                    "shot_size": "wide" if i == 1 else "closeup",
                    "camera_move": "pan_right" if i == 1 else "static",
                    "visual_prompt": f"Cinematic demo frame {i} with warm key lighting",
                    "end_prompt": "",
                    "motion_prompt": "Smooth cinema movement",
                    "negative_prompt": "blurry",
                    "character_ids": [],
                    "speaker_id": "",
                }
                for i in range(1, 5)
            ],
        }
    elif schema is CharacterPrompt or name == "CharacterPrompt":
        payload = {
            "visual_prompt": "Expressive stylized character reference sheet on clean warm studio backdrop",
            "negative_prompt": "multiple characters, blurry, watermark",
        }
    elif schema is TranslatedScenePrompts or name == "TranslatedScenePrompts":
        payload = {
            "visual_prompt": "Warm cinematic demo scene with balanced composition",
            "end_prompt": "Warm cinematic demo scene finishing beat",
            "motion_prompt": "Smooth steady camera movement",
            "negative_prompt": "blurry, watermark",
        }
    elif schema is WizardCastProposal or name == "WizardCastProposal":
        payload = {
            "title": "Demo · The Clockwork Lantern",
            "logline": "A deterministic demo series showing ShortsFlow without a GPU.",
            "continuity_note": "Warm amber palette and crisp stylized shapes.",
            "ingredients": [
                {
                    "name": "Milo the Tinkerer",
                    "ingredient_type": "character",
                    "description": "Cheerful young clockmaker wearing brass goggles and an olive apron",
                    "voice_hint": "warm male",
                },
                {
                    "name": "Harbor Workshop",
                    "ingredient_type": "location",
                    "description": "Cozy timber workshop filled with glowing brass lanterns overlooking the bay",
                    "voice_hint": "",
                },
            ],
        }
    elif schema is PublishMetadata or name == "PublishMetadata":
        payload = {
            "title": "The Clockwork Lantern (ShortsFlow Demo)",
            "hook": "Watch a 15-second animated short built 100% locally!",
            "description": "Generated in ShortsFlow GPU-free Demo Mode.",
            "hashtags": ["#ShortsFlow", "#LocalAI", "#Animation", "#Demo"],
        }
    else:
        payload = {}

    validated = schema.model_validate(payload).model_dump()
    return validated, {"demo_mode": True, "model": model or "demo-llm"}


def demo_generate_image(prompt: str, output: Path, settings: dict, on_progress=None) -> None:
    """Render a deterministic, legible placeholder cinema frame (PNG) via Pillow."""
    if on_progress:
        on_progress("Demo modu · örnek kare çiziliyor (CPU)…")
    width = max(256, int(settings.get("width") or 720))
    height = max(256, int(settings.get("height") or 1280))
    seed = _seed_int(f"{prompt}:{settings.get('seed', 0)}")

    r1 = 24 + (seed % 70)
    g1 = 32 + ((seed >> 8) % 80)
    b1 = 54 + ((seed >> 16) % 100)
    r2 = min(255, r1 + 95)
    g2 = min(255, g1 + 70)
    b2 = min(255, b1 + 55)

    img = Image.new("RGB", (width, height), (r1, g1, b1))
    draw = ImageDraw.Draw(img)
    steps = 32
    for i in range(steps):
        t = i / max(1, steps - 1)
        color = (
            int(r1 + (r2 - r1) * t),
            int(g1 + (g2 - g1) * t),
            int(b1 + (b2 - b1) * t),
        )
        y0 = int(height * i / steps)
        y1 = int(height * (i + 1) / steps) + 1
        draw.rectangle([0, y0, width, y1], fill=color)

    # Subtle framing guides & demo badge
    margin = max(16, min(width, height) // 18)
    draw.rectangle([margin, margin, width - margin, height - margin], outline=(245, 220, 170), width=2)
    draw.rectangle([margin + 12, margin + 12, margin + 210, margin + 40], fill=(15, 20, 30))
    draw.text((margin + 20, margin + 20), "SHORTSFLOW DEMO (NO GPU)", fill=(250, 204, 21))

    snippet = (prompt or "Demo Frame").strip().replace("\n", " ")[:120]
    lines = [snippet[i:i + 42] for i in range(0, len(snippet), 42)] or ["Demo Frame"]
    y_text = height // 2 - len(lines) * 10
    for line in lines[:4]:
        draw.text((margin + 24, y_text), line, fill=(248, 250, 252))
        y_text += 20

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    img.save(output, format="PNG")


def demo_synthesize_wav(text: str, output: Path, voice_id: str = "demo") -> None:
    """Synthesize a clean, audible deterministic WAV clip without external TTS binaries."""
    words = max(1, len((text or "").split()))
    duration = max(1.6, min(4.2, words * 0.28))
    sample_rate = 24000
    total_samples = int(duration * sample_rate)
    base_freq = 220.0 + (_seed_int(voice_id) % 140)

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    frames = bytearray()
    for i in range(total_samples):
        t = i / sample_rate
        # Soft syllabic envelope so media.verify_narration sees natural modulated speech energy
        env = 0.5 * (1.0 - math.cos(2.0 * math.pi * min(1.0, t / 0.08)))
        if duration - t < 0.12:
            env *= max(0.0, (duration - t) / 0.12)
        syllable = 0.55 + 0.45 * abs(math.sin(2.0 * math.pi * 3.2 * t))
        sample = (
            0.22 * math.sin(2.0 * math.pi * base_freq * t)
            + 0.10 * math.sin(2.0 * math.pi * (base_freq * 1.5) * t)
        ) * env * syllable
        val = max(-32767, min(32767, int(sample * 32767)))
        frames.extend(struct.pack("<h", val))

    with wave.open(str(output), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))


def demo_seed_store(store, owner: str = "local") -> None:
    """Seed one sample series & episode when launching in GPU-free Demo Mode on an empty DB."""
    if store.list(owner, "project") or store.list(owner, "series"):
        return
    series_data = Series(
        name="Demo · The Clockwork Lantern",
        logline="Sample GPU-free demo series showing storyboard, hybrid shots, queue & export.",
        style="animation_2d",
        episode_duration=15,
        episode_count=1,
        defaults={
            "aspect_ratio": "16:9-480p",
            "width": 832,
            "height": 480,
            "image": "flux2-klein-4b",
            "video": "still-motion",
            "voice": "tr_TR-dfki-medium",
            "renderer": "ffmpeg",
            "language": "en",
            "caption_style": "shorts",
            "bgm": "calm_ambient",
        },
    ).model_dump()
    series_row = store.save(owner, "series", series_data)
    script_payload, _ = demo_generate_json("demo", GeneratedScript)
    for idx, sc in enumerate(script_payload.get("scenes") or [], 1):
        sc["id"] = f"scene-{idx:02d}"
    project_data = Project(
        name="Demo · Episode 01: The Lantern Awakes",
        brief="A small brass lantern guides a traveler through a misty autumn town.",
        style="animation_2d",
        duration=15,
        series=series_data["name"],
        series_id=series_row["id"],
        episode=1,
        episode_count=1,
        scene_count=3,
        settings=series_data["defaults"],
        script=script_payload,
    ).model_dump()
    store.save(owner, "project", project_data)
