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
from backend.services.director import DirectorEngine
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
        raise ValueError("Invalid WAV payload")
    pcm = wav_bytes[idx + 8 :]
    dur = len(pcm) / float(channels * sampwidth * framerate)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out_wf:
        out_wf.setnchannels(channels)
        out_wf.setsampwidth(sampwidth)
        out_wf.setframerate(framerate)
        out_wf.writeframes(pcm)
    return buf.getvalue(), dur


def extract_html(raw: str) -> str:
    m = re.search(r"```(?:html)?\s*(<!DOCTYPE html>.*?)```", raw, flags=re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    idx = raw.find("<!DOCTYPE html>")
    if idx != -1:
        end = raw.rfind("</html>")
        return raw[idx : end + 7] if end != -1 else raw[idx:]
    return raw.strip()


async def main() -> int:
    niche = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in ("girls", "animals") else "animals"
    topic_arg = sys.argv[2] if len(sys.argv) > 2 else "auto"

    storage_root = Path(os.getenv("STORAGE_ROOT", "./local_storage")).resolve()
    settings = get_settings()

    pool = await create_db_pool(settings.database_url)
    await apply_migrations(pool)

    try:
        async with pool.acquire() as conn:
            brand_row = await conn.fetchrow(
                """
                SELECT b.*, c.name AS char_name, c.character_prompt, c.voice_profile, n.id AS niche_id
                FROM brand_profiles b
                JOIN niches n ON n.id = b.niche_id
                JOIN characters c ON c.id = b.character_id
                WHERE n.slug = $1 AND b.is_active = TRUE
                ORDER BY b.created_at ASC
                LIMIT 1
                """,
                niche,
            )
            if brand_row is None:
                raise RuntimeError(f"No active brand_profile found for niche={niche}")

            recent_rows = await conn.fetch(
                "SELECT title FROM ideas WHERE niche_id = $1 ORDER BY created_at DESC LIMIT 20",
                brand_row["niche_id"],
            )
            recent_titles = [r["title"] for r in recent_rows]

        budget = BudgetController(pool, settings)
        triklz = Triklz27Client(settings.triklz27_api_key, settings.triklz27_base_url)
        kokoro = KokoroTTSProvider(settings.kokoro_base_url)
        router = ModelRouter(budget, [triklz], [], [kokoro])

        director = DirectorEngine(router)
        print(f"[1/4] OpenMotion Director: Planning episode for {brand_row['channel_handle']}...")
        plan = await director.brainstorm_and_select(
            niche=niche,  # type: ignore[arg-type]
            brand_profile=dict(brand_row),
            character_name=brand_row["char_name"],
            character_prompt=brand_row["character_prompt"],
            recent_titles=recent_titles,
            forced_topic=topic_arg,
        )
        print(f"  Concept: '{plan.idea_title}' | Mood: {plan.mood} | Score: {plan.score_total}")

        editorial = EditorialEngine(router)
        script = await editorial.generate_script(
            niche=niche,  # type: ignore[arg-type]
            character_name=plan.character_name,
            character_prompt=plan.character_prompt,
            topic=f"{plan.idea_title} — {plan.idea_concept}. Mood: {plan.mood}",
            model="claude-haiku-4-5",
        )

        job_dir = storage_root / "jobs" / "openmotion_run"
        job_dir.mkdir(parents=True, exist_ok=True)

        print("[2/4] Synthesizing Kokoro voiceover...")
        voice = brand_row["voice_profile"].get("kokoro_voice", "am_adam")
        tts_resp = await router.run_tts(
            TTSRequest(text=script.voiceover, voice=voice, speed=float(brand_row["voice_profile"].get("speed", 1.02))),
            scope=niche,  # type: ignore[arg-type]
        )
        fixed_wav, total_sec = normalize_streamed_wav(tts_resp.audio_bytes)
        audio_path = job_dir / "voiceover.wav"
        audio_path.write_bytes(fixed_wav)
        total_sec = min(40.0, max(8.0, total_sec))
        print(f"  Duration: {total_sec:.2f}s")

        print("[3/4] Generating HyperFrames HTML + GSAP motion timeline via claude-sonnet-5...")
        per_scene = total_sec / len(script.scenes)
        scene_prompts = "\n".join(
            f"Scene {i+1} ({i*per_scene:.1f}s - {(i+1)*per_scene:.1f}s): {s.action}. Spoken line: \"{s.spoken_line}\""
            for i, s in enumerate(script.scenes)
        )

        html_prompt = f"""You are an OpenMotion & HyperFrames lead animator creating a high-retention 1080x1920 vertical TikTok video.
Channel: {plan.channel_handle}
Aesthetic: {brand_row['signature_style']}
Brand Colors: Background={plan.palette['bg_hex']}, Primary Accent={plan.palette['primary_hex']}, Secondary={plan.palette['secondary_hex']}, Text={plan.palette['text_hex']}
Mood: {plan.mood} ({plan.lighting_rig})
Duration: {total_sec:.2f} seconds total.

Hook: "{script.hook}"
Scenes ({len(script.scenes)} scenes, ~{per_scene:.1f}s each):
{scene_prompts}

STRICT HYPERFRAMES COMPOSITION RULES:
1. Write a complete, standalone index.html (1080x1920px fixed, overflow:hidden).
2. Load GSAP 3.12+ via CDN: <script src="https://cdnjs.cloudflare.com/ajax/libs/gsap/3.12.5/gsap.min.js"></script>
3. Include audio tag: <audio id="bg-audio" src="voiceover.wav" preload="auto"></audio>
4. Visual Design:
   - Rich dark gradient background using {plan.palette['bg_hex']}.
   - Floating glowing particles and dynamic light beam reflecting the mood ({plan.mood}).
   - Top safe zone: Channel badge "{plan.channel_handle}" + Animated hook card ("{script.hook}") with glowing border in {plan.palette['primary_hex']}.
   - Center visual stage: Beautiful stylized animated SVG/vector illustration representing the story (smooth floating, eyes blinking, ear twitching, subtle camera zoom).
   - Bottom safe zone (bottom: 420px): Kinetic word-by-word animated captions highlighting current words in {plan.palette['primary_hex']}.
   - Top progress bar (top: 80px, height: 8px) filling from 0% to 100% over {total_sec:.2f}s.
5. HyperFrames seekable animation contract:
   - Create a paused GSAP timeline: const tl = gsap.timeline({{ paused: true }});
   - Synchronize all scene reveals, SVG camera moves, text animations, and progress bar to this single timeline lasting exactly {total_sec:.2f}s!
   - Expose the timeline for HyperFrames: window.__timelines = [tl];
6. Return ONLY the raw valid HTML inside a single ```html block. No conversational filler.
"""
        resp = await router.run_text(
            TextGenerationRequest(
                prompt=html_prompt,
                system_prompt="You are an expert HyperFrames & GSAP video developer. Output raw index.html only.",
                model="claude-sonnet-5",
                max_tokens=3800,
                temperature=0.25,
            ),
            scope=niche,  # type: ignore[arg-type]
        )
        html_code = extract_html(resp.text)
        comp_dir = job_dir / "composition"
        comp_dir.mkdir(parents=True, exist_ok=True)
        (comp_dir / "index.html").write_text(html_code, encoding="utf-8")
        shutil.copy2(audio_path, comp_dir / "voiceover.wav")

        print("[4/4] HyperFrames composition ready! Rendering deterministic MP4...")
        renders_dir = storage_root / "renders"
        renders_dir.mkdir(parents=True, exist_ok=True)
        final_mp4 = renders_dir / f"openmotion_{niche}_{plan.skill_name}.mp4"

        # Рендеринг HyperFrames через официальный CLI
        render_cmd = [
            "npx", "hyperframes", "render",
            str(comp_dir),
            "--output", str(final_mp4),
            "--fps", "30",
            "--width", "1080",
            "--height", "1920",
        ]
        run_res = subprocess.run(render_cmd, capture_output=True, text=True)
        print(run_res.stdout[-1200:])
        if run_res.returncode != 0:
            print(f"hyperframes render stderr:\n{run_res.stderr[-1000:]}")
            raise RuntimeError(f"HyperFrames render exited with code {run_res.returncode}")

        print(f"SUCCESS: OpenMotion video rendered -> {final_mp4} ({final_mp4.stat().st_size} bytes)")
        return 0
    finally:
        await pool.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))