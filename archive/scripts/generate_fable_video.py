import asyncio
import io
import json
import os
from pathlib import Path
import sys
import wave

from backend.config import get_settings
from backend.database.migrate import apply_migrations
from backend.database.pool import create_db_pool
from backend.services.budget import BudgetController
from backend.services.editorial import EditorialEngine
from providers.base import TTSRequest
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


async def main() -> int:
    niche = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in ("girls", "animals") else "animals"
    topic = sys.argv[2] if len(sys.argv) > 2 else "Why cats stare at empty corners at 3 AM"
    storage_root = Path(os.getenv("STORAGE_ROOT", "/storage")).resolve()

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
        print(f"[1/3] Writing compact script via claude-haiku-4-5 ({niche})...")
        script = await editorial.generate_script(
            niche=niche,  # type: ignore[arg-type]
            character_name="Miso" if niche == "animals" else "Elena",
            character_prompt="Stylized animated character",
            topic=topic,
            model="claude-haiku-4-5",
        )

        job_dir = storage_root / "jobs" / "fable_run"
        job_dir.mkdir(parents=True, exist_ok=True)

        print("[2/3] Synthesizing Kokoro-82M voiceover...")
        voice = "am_adam" if niche == "animals" else "af_heart"
        tts_resp = await router.run_tts(TTSRequest(text=script.voiceover, voice=voice, speed=1.02), scope=niche)  # type: ignore[arg-type]
        fixed_wav, measured_sec = normalize_streamed_wav(tts_resp.audio_bytes)
        audio_path = job_dir / "voiceover.wav"
        audio_path.write_bytes(fixed_wav)
        total_sec = min(45.0, max(8.0, measured_sec))

        per_scene = round(total_sec / len(script.scenes), 2)
        palette = ["#FDE047", "#38BDF8", "#F472B6", "#34D399"]
        tags = ["curious", "mystery", "shock", "laugh"]
        motion_scenes = []
        subtitles = []
        cursor = 0.0

        for idx, s in enumerate(script.scenes):
            motion_scenes.append(
                {
                    "sceneId": s.scene_id,
                    "headline": s.action[:72] or s.spoken_line[:72],
                    "visualTag": tags[idx % len(tags)],
                    "accentHex": palette[idx % len(palette)],
                    "durationSec": per_scene,
                }
            )
            subtitles.append(
                {
                    "text": s.spoken_line,
                    "startSec": round(cursor + 0.1, 2),
                    "endSec": round(cursor + per_scene - 0.1, 2),
                }
            )
            cursor += per_scene

        props = {
            "hookText": script.hook,
            "niche": niche,
            "durationSec": round(total_sec, 2),
            "scenes": motion_scenes,
            "subtitles": subtitles,
            "audioUrl": str(audio_path),
        }
        (job_dir / "props.json").write_text(json.dumps(props, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[3/3] Motion props ready ({total_sec:.2f}s)!")
        return 0
    finally:
        await pool.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))