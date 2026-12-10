import asyncio
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import wave

from backend.config import get_settings
from backend.database.migrate import apply_migrations
from backend.database.pool import create_db_pool
from backend.services.budget import BudgetController
from backend.services.editorial import EditorialEngine
from providers.base import TTSRequest, TextGenerationRequest
from providers.router import ModelRouter
from providers.triklz27.client import Triklz27Client
from providers.tts.kokoro_client import KokoroTTSProvider


def normalize_streamed_wav(wav_bytes: bytes) -> tuple[bytes, float]:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        channels, sampwidth, framerate = wf.getnchannels(), wf.getsampwidth(), wf.getframerate()
    idx = wav_bytes.find(b"data")
    if idx == -1 or idx + 8 >= len(wav_bytes):
        raise ValueError("Invalid WAV")
    pcm = wav_bytes[idx + 8 :]
    dur = len(pcm) / float(channels * sampwidth * framerate)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out_wf:
        out_wf.setnchannels(channels)
        out_wf.setsampwidth(sampwidth)
        out_wf.setframerate(framerate)
        out_wf.writeframes(pcm)
    return buf.getvalue(), dur


def extract_tsx(raw: str) -> str:
    match = re.search(r"```(?:tsx|typescript|ts|jsx)?\s*(.*?)```", raw, flags=re.DOTALL)
    return (match.group(1) if match else raw).strip()


async def main() -> int:
    niche = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in ("girls", "animals") else "animals"
    topic = sys.argv[2] if len(sys.argv) > 2 else "Why cats stare at empty corners at 3 AM"
    storage_root = Path(os.getenv("STORAGE_ROOT", "/storage")).resolve()
    remotion_dir = Path(os.getenv("REMOTION_DIR", "/app/video-engine/remotion")).resolve()

    settings = get_settings()
    if not settings.triklz27_api_key:
        print("ERROR: TRIKLZ27_API_KEY missing")
        return 1

    pool = await create_db_pool(settings.database_url)
    await apply_migrations(pool)

    try:
        budget = BudgetController(pool, settings)
        triklz = Triklz27Client(settings.triklz27_api_key, settings.triklz27_base_url)
        kokoro = KokoroTTSProvider(settings.kokoro_base_url)
        router = ModelRouter(budget, [triklz], [], [kokoro])

        editorial = EditorialEngine(router)
        print(f"[1/4] Writing script via claude-fable-5-2 ({niche})...")
        script = await editorial.generate_script(
            niche=niche,  # type: ignore[arg-type]
            character_name="Miso" if niche == "animals" else "Elena",
            character_prompt="Stylized animated character",
            topic=topic,
            model="claude-fable-5-2",
        )

        job_dir = storage_root / "jobs" / "fable_run"
        job_dir.mkdir(parents=True, exist_ok=True)

        print("[2/4] Synthesizing Kokoro-82M voiceover...")
        voice = "am_adam" if niche == "animals" else "af_heart"
        tts_resp = await router.run_tts(TTSRequest(text=script.voiceover, voice=voice, speed=1.02), scope=niche)  # type: ignore[arg-type]
        fixed_wav, measured_sec = normalize_streamed_wav(tts_resp.audio_bytes)
        audio_path = job_dir / "voiceover.wav"
        audio_path.write_bytes(fixed_wav)
        total_sec = min(45.0, max(8.0, measured_sec))

        per_scene = total_sec / len(script.scenes)
        subtitles = []
        cursor = 0.0
        for s in script.scenes:
            subtitles.append({"text": s.spoken_line, "startSec": round(cursor + 0.1, 2), "endSec": round(cursor + per_scene - 0.1, 2)})
            cursor += per_scene

        props = {
            "hookText": script.hook,
            "durationSec": round(total_sec, 2),
            "subtitles": subtitles,
            "audioUrl": str(audio_path),
        }
        (job_dir / "props.json").write_text(json.dumps(props, indent=2), encoding="utf-8")

        print("[3/4] Generating bespoke Remotion TSX motion graphics via claude-fable-5-2...")
        scene_summary = "\n".join(
            f"- Scene {i+1} ({round(i*per_scene,1)}s..{round((i+1)*per_scene,1)}s): {s.action} | {s.visual_description}"
            for i, s in enumerate(script.scenes)
        )
        tsx_prompt = f"""Write a complete, self-contained Remotion React TypeScript component for a 1080x1920 30fps vertical TikTok video.
Target file: src/FableCustomScene.tsx

Exact exported signature required:
import React from "react";
import {{ AbsoluteFill, Audio, Sequence, interpolate, spring, random, useCurrentFrame, useVideoConfig }} from "remotion";
import type {{ SubtitleWord }} from "./types";

export interface FableProps {{
  hookText: string;
  durationSec: number;
  subtitles: SubtitleWord[];
  audioUrl?: string;
}}

export const FableCustomScene: React.FC<FableProps> = ({{ hookText, durationSec, subtitles, audioUrl }}) => {{ ... }}

Story & Scenes ({total_sec:.1f}s total):
Hook: {script.hook}
{scene_summary}

Strict rules:
1. Build rich, expressive animated SVG vector characters/objects, layered gradients, particle sparkles, glowing shapes, smooth spring physics, and dynamic kinetic typography synced to frame/fps!
2. Frame 0 MUST already be bright and colorful (NO black fade-in).
3. Use ONLY Remotion hooks (useCurrentFrame, useVideoConfig, spring, interpolate, random). NEVER use Math.random(), CSS @keyframes, CSS transitions, or external image URLs.
4. Keep captions inside bottom: 420, left: 64, right: 160 (safe zone), bold uppercase words, high contrast!
5. Render {{audioUrl ? <Audio src={{audioUrl}} /> : null}} at the end.
6. Return ONLY raw valid TypeScript code inside a single ```tsx block.
"""
        tsx_target = remotion_dir / "src" / "FableCustomScene.tsx"
        last_ts_error = ""
        for attempt in range(1, 4):
            err_hint = f"\nPrevious TypeScript error to fix:\n{last_ts_error}\n" if last_ts_error else ""
            code_resp = await router.run_text(
                TextGenerationRequest(
                    prompt=tsx_prompt + err_hint,
                    system_prompt="You are an expert Remotion motion graphics engineer. Output valid TypeScript React TSX only.",
                    model="claude-fable-5-2",
                    max_tokens=4500,
                    temperature=0.35 if attempt == 1 else 0.15,
                ),
                scope=niche,  # type: ignore[arg-type]
            )
            tsx_code = extract_tsx(code_resp.text)
            tsx_target.write_text(tsx_code, encoding="utf-8")

            check = subprocess.run(["npx", "tsc", "--noEmit"], cwd=remotion_dir, capture_output=True, text=True)
            if check.returncode == 0:
                print(f"[4/4] FableCustomScene.tsx compiled cleanly on attempt {attempt}!")
                return 0
            last_ts_error = (check.stdout + "\n" + check.stderr)[:1500]
            print(f"  [tsc retry {attempt}/3] TypeScript check failed, asking Fable 5.2 to fix...")

        print(f"ERROR: TypeScript failed after 3 attempts:\n{last_ts_error}")
        return 1
    finally:
        await pool.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))