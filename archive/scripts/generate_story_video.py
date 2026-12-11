"""Story video: director -> script -> FLUX frames with a fixed character -> Kokoro -> Remotion."""
import asyncio
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import wave

import httpx

from backend.config import get_settings
from backend.database.migrate import apply_migrations
from backend.database.pool import create_db_pool
from backend.services.budget import BudgetController
from backend.services.director import DirectorEngine
from backend.services.editorial import EditorialEngine
from generate_openmotion_video import extract_json, normalize_streamed_wav
from providers.base import ImageGenerationRequest, ProviderError, TextGenerationRequest, TTSRequest
from providers.image.cloudflare_ai import CloudflareWorkersAIProvider
from providers.router import ModelRouter
from providers.triklz27.client import Triklz27Client
from providers.tts.kokoro_client import KokoroTTSProvider

ROOT = Path(__file__).resolve().parent.parent
FPS = 30
RATE = 24000
SAMPLES_PER_FRAME = RATE // FPS


def image_ext(data: bytes) -> str:
    return "jpg" if data[:2] == b"\xff\xd8" else "png"


def shrink_reference(src: Path, dst: Path) -> bytes:
    """Cloudflare FLUX.2 принимает референсы только меньше 512x512."""
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf",
         "scale=496:496:force_original_aspect_ratio=decrease", "-frames:v", "1", str(dst)],
        check=True,
    )
    return dst.read_bytes()


async def make_image(router, niche, prompt, refs, width=768, height=1344):
    attempts = [
        (prompt, refs),
        (f"{prompt} Wholesome, family friendly.", refs),
        (f"{prompt} Wholesome, family friendly.", []),
    ]
    last: Exception | None = None
    for n, (text, ref) in enumerate(attempts, start=1):
        try:
            resp = await router.run_image(
                ImageGenerationRequest(prompt=text, width=width, height=height, reference_images=ref),
                scope=niche,
            )
            if refs and not ref:
                print("  WARNING: frame generated WITHOUT character reference")
            return resp.image_bytes
        except (ProviderError, httpx.HTTPError) as err:
            last = err
            print(f"  [image retry {n}/3] {err}")
    raise RuntimeError(f"Image generation failed: {last}")


async def plan_shots(router, niche, plan, script) -> tuple[str, list[str]]:
    actions = [s.action or s.visual_description or s.spoken_line for s in script.scenes]
    prompt = (
        f"Story: {plan.idea_concept}\nHero: {plan.character_prompt}\n"
        f"Beats: {json.dumps(actions, ensure_ascii=False)}\n"
        "Write one image-generation prompt per beat. Each describes a single photo: framing "
        "(vary close-up, medium, wide, low angle), hero pose and expression, visible objects. "
        "Do not reveal a twist before its beat. Also describe ONE setting shared by all shots. "
        'Return ONLY JSON: {"setting":"...","shots":["..."]}'
    )
    resp = await router.run_text(
        TextGenerationRequest(prompt=prompt, system_prompt="Return ONLY compact JSON.",
                              model="claude-haiku-4-5", max_tokens=1200, temperature=0.4),
        scope=niche,
    )
    try:
        data = json.loads(extract_json(resp.text), strict=False)
        shots = [str(x) for x in data["shots"]]
        if len(shots) == len(actions):
            return str(data["setting"]), shots
        print("  WARNING: wrong shot count, using script actions")
    except (ValueError, KeyError, TypeError) as err:
        print(f"  WARNING: shot plan unreadable ({err}), using script actions")
    return "the same cozy room at night", actions


def spread_words(text: str, duration: float) -> list[dict]:
    words = text.split()
    total = sum(len(w) + 1 for w in words) or 1
    out, t = [], 0.0
    for w in words:
        step = duration * (len(w) + 1) / total
        out.append({"word": w, "start_time": t, "end_time": t + step})
        t += step
    return out


async def speak(router, niche, base_url, text, voice, speed) -> tuple[bytes, list[dict]]:
    """PCM 24 kHz mono и тайминги слов; без них слова распределяются по длине."""
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(
                f"{base_url.rstrip('/')}/dev/captioned_speech",
                json={"model": "kokoro", "input": text, "voice": voice, "speed": speed,
                      "response_format": "wav", "stream": False},
            )
        resp.raise_for_status()
        data = resp.json()
        raw = base64.b64decode(data["audio"])
        stamps = data.get("timestamps") or []
    except (httpx.HTTPError, ValueError, KeyError) as err:
        print(f"  WARNING: no word timestamps ({err})")
        tts = await router.run_tts(TTSRequest(text=text, voice=voice, speed=speed), scope=niche)
        raw, stamps = tts.audio_bytes, []

    wav, duration = normalize_streamed_wav(raw)
    pcm = wav[wav.find(b"data") + 8:]
    return pcm, stamps or spread_words(text, duration)


def merge_words(stamps: list[dict], offset: float) -> list[dict]:
    """Приклеивает знаки препинания к предыдущему слову и сдвигает время."""
    out: list[dict] = []
    for s in stamps:
        word = str(s["word"]).strip()
        if not word:
            continue
        end = offset + float(s["end_time"])
        if out and not any(c.isalnum() for c in word):
            out[-1]["text"] += word
            out[-1]["endSec"] = round(end, 3)
            continue
        out.append({"text": word, "startSec": round(offset + float(s["start_time"]), 3),
                    "endSec": round(end, 3)})
    return out


async def main() -> int:
    niche = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in ("girls", "animals") else "animals"
    topic = sys.argv[2] if len(sys.argv) > 2 else "auto"
    storage = Path(os.getenv("STORAGE_ROOT", "./local_storage")).resolve()
    job = storage / "jobs" / "story_run"
    job.mkdir(parents=True, exist_ok=True)

    settings = get_settings()
    if not (settings.cf_account_id and settings.cf_api_token):
        raise RuntimeError("CF_ACCOUNT_ID / CF_API_TOKEN are missing")

    pool = await create_db_pool(settings.database_url)
    await apply_migrations(pool)
    try:
        brand = await pool.fetchrow(
            """
            SELECT b.*, c.slug AS char_slug, c.name AS char_name, c.character_prompt,
                   c.voice_profile, n.id AS niche_id
            FROM brand_profiles b
            JOIN niches n ON n.id = b.niche_id
            JOIN characters c ON c.id = b.character_id
            WHERE n.slug = $1 AND b.is_active = TRUE
            ORDER BY b.created_at LIMIT 1
            """,
            niche,
        )
        if brand is None:
            raise RuntimeError(f"No active brand_profile for niche={niche}")
        recent = await pool.fetch(
            "SELECT title FROM ideas WHERE niche_id = $1 ORDER BY created_at DESC LIMIT 20",
            brand["niche_id"],
        )

        router = ModelRouter(
            BudgetController(pool, settings),
            [Triklz27Client(settings.triklz27_api_key, settings.triklz27_base_url)],
            [CloudflareWorkersAIProvider(settings.cf_account_id, settings.cf_api_token)],
            [KokoroTTSProvider(settings.kokoro_base_url)],
        )

        print("[1/5] Director and script...")
        plan = await DirectorEngine(router).brainstorm_and_select(
            niche=niche, brand_profile=dict(brand), character_name=brand["char_name"],
            character_prompt=brand["character_prompt"],
            recent_titles=[r["title"] for r in recent], forced_topic=topic,
        )
        print(f"  Concept: {plan.idea_title} | Score: {plan.score_total}")
        script = await EditorialEngine(router).generate_script(
            niche=niche, character_name=plan.character_name,
            character_prompt=plan.character_prompt,
            topic=f"{plan.idea_title}: {plan.idea_concept}. Mood: {plan.mood}",
        )
        (job / "script.json").write_text(script.model_dump_json(indent=2), encoding="utf-8")

        print("[2/5] Character reference...")
        stored = ROOT / "assets" / "characters" / f"{brand['char_slug']}.png"
        source = stored
        if not stored.exists():
            data = await make_image(
                router, niche,
                f"Character reference portrait: {brand['character_prompt']}. Whole body, facing "
                "the camera, plain neutral background, soft even light, no text.",
                [], 1024, 1024,
            )
            source = job / f"new_reference.{image_ext(data)}"
            source.write_bytes(data)
            print(f"  New reference created. Commit it as {stored.relative_to(ROOT)} to keep it.")
        reference = shrink_reference(source, job / f"{brand['char_slug']}.png")

        print("[3/5] Frames...")
        setting, shots = await plan_shots(router, niche, plan, script)
        images = []
        for i, shot in enumerate(shots, start=1):
            data = await make_image(
                router, niche,
                "The same character as in image 0, identical face, markings and colors: "
                f"{brand['character_prompt']}. Shot: {shot}. Setting: {setting}. "
                f"Lighting: {plan.lighting_rig}. Vertical cinematic photograph, subject in the "
                "middle of the frame, no text, no letters, no watermark.",
                [reference],
            )
            path = job / f"scene_{i}.{image_ext(data)}"
            path.write_bytes(data)
            images.append(path)

        print("[4/5] Voice...")
        voice = brand["voice_profile"].get("kokoro_voice", "am_adam")
        speed = float(brand["voice_profile"].get("speed", 1.0))
        audio, words, scenes, frames_done = bytearray(), [], [], 0
        for i, (scene, image) in enumerate(zip(script.scenes, images)):
            pcm, stamps = await speak(
                router, niche, settings.kokoro_base_url, scene.spoken_line, voice, speed
            )
            pause = 0.7 if i == len(images) - 1 else 0.15
            samples = len(pcm) // 2 + int(pause * RATE)
            frames = -(-samples // SAMPLES_PER_FRAME)  # целое число кадров: без рассинхрона
            words += merge_words(stamps, frames_done / FPS)
            audio += pcm + b"\0" * (frames * SAMPLES_PER_FRAME * 2 - len(pcm))
            scenes.append({"sceneId": f"s{i}", "imageUrl": str(image), "durationSec": frames / FPS,
                           "motionPreset": scene.camera_movement})
            frames_done += frames

        voice_path = job / "voiceover.wav"
        with wave.open(str(voice_path), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATE)
            out.writeframes(bytes(audio))

        props = {"hookText": script.hook, "handle": plan.channel_handle,
                 "accentHex": plan.palette.get("primary_hex", "#FDE047"),
                 "scenes": scenes, "words": words, "audioUrl": str(voice_path)}
        props_path = job / "props.json"
        props_path.write_text(json.dumps(props, indent=2, ensure_ascii=False), encoding="utf-8")

        print(f"[5/5] Rendering {frames_done / FPS:.1f}s...")
        final = storage / "renders" / f"story_{niche}.mp4"
        subprocess.run(
            ["node", "render.mjs", "--comp", "StoryVideo9x16", "--props", str(props_path),
             "--out", str(final)],
            cwd=ROOT / "video-engine" / "remotion",
            env={**os.environ, "STORAGE_ROOT": str(storage)},
            check=True,
        )
        print(f"SUCCESS: {final}")
        return 0
    finally:
        await pool.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
