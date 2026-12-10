import asyncio
import io
import json
from pathlib import Path
import sys
import wave

from backend.config import get_settings
from backend.database.migrate import apply_migrations
from backend.database.pool import create_db_pool
from backend.services.budget import BudgetController
from backend.services.editorial import EditorialEngine
from providers.base import ImageGenerationRequest, ImageGenerationResponse, ImageProvider, ProviderError, TTSRequest
from providers.image.cloudflare_ai import CloudflareWorkersAIProvider
from providers.image.nvidia_nim import NvidiaNIMImageProvider
from providers.router import ModelRouter
from providers.triklz27.client import Triklz27Client
from providers.tts.kokoro_client import KokoroTTSProvider


def normalize_streamed_wav(wav_bytes: bytes) -> tuple[bytes, float]:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()

    data_marker = wav_bytes.find(b"data")
    if data_marker == -1 or data_marker + 8 >= len(wav_bytes):
        raise ValueError("Invalid WAV payload: missing data chunk.")

    pcm_data = wav_bytes[data_marker + 8 :]
    bytes_per_sec = channels * sampwidth * framerate
    duration_sec = len(pcm_data) / float(bytes_per_sec)

    out_buf = io.BytesIO()
    with wave.open(out_buf, "wb") as out_wf:
        out_wf.setnchannels(channels)
        out_wf.setsampwidth(sampwidth)
        out_wf.setframerate(framerate)
        out_wf.writeframes(pcm_data)
    return out_buf.getvalue(), duration_sec


async def generate_scene_with_recovery(
    router: ModelRouter,
    niche: str,
    scene_prompt: str,
    character_prompt: str,
    first_scene_bytes: bytes | None,
) -> ImageGenerationResponse:
    # Используем экономичный flux-2-klein-4b (~104 neurons/фото вместо 1,546 у 9b)
    refs = [first_scene_bytes] if first_scene_bytes else []
    prompts_to_try = [
        (scene_prompt, refs),
        (f"{scene_prompt}, wholesome cozy everyday photography, soft natural lighting", []),
        (f"{character_prompt}, peaceful wholesome cozy indoor scene, high detail photography", []),
    ]

    last_err: Exception | None = None
    for idx, (prompt, ref_imgs) in enumerate(prompts_to_try, start=1):
        try:
            return await router.run_image(
                ImageGenerationRequest(
                    prompt=prompt,
                    width=768,
                    height=1344,
                    model="@cf/black-forest-labs/flux-2-klein-4b",
                    reference_images=ref_imgs,
                ),
                scope=niche,  # type: ignore[arg-type]
            )
        except ProviderError as err:
            last_err = err
            if "429" in str(err):
                # Если все настроенные провайдеры отдали квоту 429 — повторный запрос бессмыслен
                break
            print(f"  [retry {idx}/3] image call failed ({err}); trying safer prompt...")

    raise last_err or RuntimeError("All image generation attempts failed.")


async def main() -> int:
    niche = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in ("girls", "animals") else "animals"
    topic = sys.argv[2] if len(sys.argv) > 2 else "A curious cat discovers a warm toaster in a cozy kitchen"

    settings = get_settings()
    if not settings.triklz27_api_key:
        print("ERROR: TRIKLZ27_API_KEY missing in .env")
        return 1
    if not (settings.cf_account_id and settings.cf_api_token) and not settings.nvidia_api_key:
        print("ERROR: Provide CF_ACCOUNT_ID/CF_API_TOKEN or NVIDIA_API_KEY in .env")
        return 1

    pool = await create_db_pool(settings.database_url)
    await apply_migrations(pool)

    try:
        async with pool.acquire() as conn:
            char_row = await conn.fetchrow(
                """
                SELECT c.id, c.name, c.character_prompt, c.voice_profile, n.id AS niche_id
                FROM characters c
                JOIN niches n ON n.id = c.niche_id
                WHERE n.slug = $1 AND c.is_active = TRUE
                ORDER BY c.created_at ASC
                LIMIT 1
                """,
                niche,
            )
            if char_row is None:
                print(f"ERROR: No character found for niche={niche}")
                return 1

        budget = BudgetController(pool, settings)
        triklz = Triklz27Client(settings.triklz27_api_key, settings.triklz27_base_url)
        kokoro = KokoroTTSProvider(settings.kokoro_base_url)

        text_providers = [triklz]
        image_providers: list[ImageProvider] = []
        if settings.cf_account_id and settings.cf_api_token:
            cf = CloudflareWorkersAIProvider(settings.cf_account_id, settings.cf_api_token)
            text_providers.append(cf)
            image_providers.append(cf)
        if settings.nvidia_api_key:
            image_providers.append(NvidiaNIMImageProvider(settings.nvidia_api_key))

        router = ModelRouter(
            budget=budget,
            text_providers=text_providers,
            image_providers=image_providers,
            tts_providers=[kokoro],
        )

        editorial = EditorialEngine(router)
        print(f"[1/4] Generating script via triklz27 ({niche})...")
        script = await editorial.generate_script(
            niche=niche,  # type: ignore[arg-type]
            character_name=char_row["name"],
            character_prompt=char_row["character_prompt"],
            topic=topic,
        )

        job_dir = Path("/storage/jobs/first_ai_run")
        job_dir.mkdir(parents=True, exist_ok=True)
        (job_dir / "script.json").write_text(script.model_dump_json(indent=2), encoding="utf-8")

        print(f"[2/4] Synthesizing voiceover via Kokoro-82M ({char_row['voice_profile'].get('kokoro_voice', 'af_heart')})...")
        tts_resp = await router.run_tts(
            TTSRequest(
                text=script.voiceover,
                voice=char_row["voice_profile"].get("kokoro_voice", "af_heart"),
                speed=float(char_row["voice_profile"].get("speed", 1.0)),
            ),
            scope=niche,  # type: ignore[arg-type]
        )
        fixed_wav_bytes, measured_sec = normalize_streamed_wav(tts_resp.audio_bytes)
        audio_path = job_dir / "voiceover.wav"
        audio_path.write_bytes(fixed_wav_bytes)
        total_audio_sec = min(60.0, max(6.0, measured_sec))
        print(f"  Voiceover duration: {measured_sec:.2f}s (target video: {total_audio_sec:.2f}s)")

        print(f"[3/4] Generating {len(script.scenes)} vertical 768x1344 scenes...")
        scene_props = []
        subtitles = []
        per_scene_sec = round(total_audio_sec / len(script.scenes), 2)
        first_scene_bytes: bytes | None = None
        cursor_sec = 0.0

        for idx, scene in enumerate(script.scenes):
            img_resp = await generate_scene_with_recovery(
                router=router,
                niche=niche,
                scene_prompt=scene.image_prompt,
                character_prompt=char_row["character_prompt"],
                first_scene_bytes=first_scene_bytes,
            )
            if first_scene_bytes is None:
                first_scene_bytes = img_resp.image_bytes

            img_path = job_dir / f"scene_{idx + 1}.png"
            img_path.write_bytes(img_resp.image_bytes)

            scene_props.append(
                {
                    "sceneId": scene.scene_id,
                    "imageUrl": str(img_path),
                    "durationSec": per_scene_sec,
                    "motionPreset": scene.camera_movement,
                }
            )
            subtitles.append(
                {
                    "text": scene.spoken_line,
                    "startSec": round(cursor_sec + 0.1, 2),
                    "endSec": round(cursor_sec + per_scene_sec - 0.1, 2),
                }
            )
            cursor_sec += per_scene_sec

        props_payload = {
            "templateId": script.format,
            "hookText": script.hook,
            "niche": niche,
            "scenes": scene_props,
            "subtitles": subtitles,
            "audioUrl": str(audio_path),
            "showSafeZones": False,
        }
        props_path = job_dir / "props.json"
        props_path.write_text(json.dumps(props_payload, indent=2, ensure_ascii=False), encoding="utf-8")

        print("[4/4] Assets + props.json ready!")
        return 0
    finally:
        await pool.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))