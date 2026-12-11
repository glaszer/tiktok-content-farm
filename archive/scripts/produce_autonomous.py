import asyncio
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import wave

from backend.config import get_settings
from backend.database.migrate import apply_migrations
from backend.database.pool import create_db_pool
from backend.services.budget import BudgetController
from backend.services.director import DirectedEpisodePlan, DirectorEngine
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


def extract_json(raw: str) -> str:
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, flags=re.DOTALL)
    if m:
        return m.group(1)
    s, e = raw.find("{"), raw.rfind("}")
    return raw[s : e + 1] if s != -1 and e != -1 else raw


def _hex_to_ass_bgr(hex_color: str) -> str:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return "&H0000E5FF"
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H00{b}{g}{r}".upper()


def _to_ass_time(sec: float) -> str:
    safe = max(0.0, sec)
    h = int(safe // 3600)
    m = int((safe % 3600) // 60)
    s = int(safe % 60)
    cs = int((safe - int(safe)) * 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def build_channel_ass(
    out_ass: Path,
    hook_text: str,
    channel_handle: str,
    primary_hex: str,
    subtitles: list[dict[str, object]],
) -> None:
    accent_ass = _hex_to_ass_bgr(primary_hex)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: BrandTag,Liberation Sans,34,&HC8FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,1,0,1,3,2,7,64,64,135,1
Style: HookStyle,Liberation Sans,66,{accent_ass},&H000000FF,&H00000000,&HA0000000,-1,0,0,0,100,100,1,0,1,6,4,8,64,160,245,1
Style: SubStyle,Liberation Sans,68,&H00FFFFFF,&H000000FF,&H00000000,&HA0000000,-1,0,0,0,100,100,1,0,1,6,4,2,64,160,410,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    total_end = max([float(s["endSec"]) for s in subtitles], default=12.0) + 0.5
    lines = [
        f"Dialogue: 2,0:00:00.00,{_to_ass_time(total_end)},BrandTag,,0,0,0,,{channel_handle}",
        f"Dialogue: 1,0:00:00.05,0:00:02.80,HookStyle,,0,0,0,,{{\\fad(120,180)}}{hook_text.upper()}",
    ]
    for sub in subtitles:
        words = str(sub["text"]).strip().split()
        if not words:
            continue
        start_s, end_s = float(sub["startSec"]), float(sub["endSec"])
        chunks = [" ".join(words[i : i + 3]) for i in range(0, len(words), 3)]
        step = max(0.25, (end_s - start_s) / len(chunks))
        for idx, chunk in enumerate(chunks):
            c_start = start_s + idx * step
            c_end = start_s + (idx + 1) * step
            lines.append(
                f"Dialogue: 0,{_to_ass_time(c_start)},{_to_ass_time(c_end)},SubStyle,,0,0,0,,{{\\fad(50,50)}}{chunk.upper()}"
            )
    out_ass.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")


async def render_3d_skill_with_brand(
    router: ModelRouter,
    plan: DirectedEpisodePlan,
    script_payload: dict[str, object],
    niche: str,
    skills_repo: Path,
    work_dir: Path,
) -> Path:
    skill_dir = skills_repo / "skills" / plan.skill_name
    skill_md = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    build_py = (skill_dir / "build.py").read_text(encoding="utf-8")

    prompt = f"""Create a JSON spec for the '{plan.skill_name}' animation skill.
Episode Title: {plan.idea_title}
Plot: {plan.idea_concept}
Character: {plan.character_name} ({plan.character_prompt})

STRICT BRAND IDENTITY & SITUATIONAL DIRECTION (must reflect in colors, lighting, and camera beats):
- Channel Palette: background={plan.palette['bg_hex']}, primary={plan.palette['primary_hex']}, secondary={plan.palette['secondary_hex']}
- Mood: {plan.mood}
- Lighting Direction: {plan.lighting_rig}
- Camera Movement Variety: {plan.camera_rig}
- Atmospheric Particles: {plan.particles}
- Story Beats: {json.dumps([s['action'] for s in script_payload['scenes']], ensure_ascii=False)}

Skill schema from repo:
--- SKILL.md ---
{skill_md[:2800]}
--- build.py DEFAULTS ---
{build_py[:4000]}

Return ONLY valid raw JSON matching the exact schema keys in build.py DEFAULTS.
"""
    spec_path = work_dir / f"episode.{plan.skill_name}.json"
    last_err = ""
    for attempt in range(1, 3):
        err_hint = f"\nFix previous build.py error:\n{last_err}\n" if last_err else ""
        resp = await router.run_text(
            TextGenerationRequest(
                prompt=prompt + err_hint,
                system_prompt="You are a 3D art director maintaining strict channel brand colors while varying camera angles and lighting per scene. Output ONLY valid JSON.",
                model="claude-sonnet-5",
                max_tokens=1800,
                temperature=0.35 if attempt == 1 else 0.15,
            ),
            scope=niche,  # type: ignore[arg-type]
        )
        spec_json = extract_json(resp.text)
        json.loads(spec_json)
        spec_path.write_text(spec_json, encoding="utf-8")

        run = subprocess.run(
            ["python3", str(skill_dir / "build.py"), str(spec_path)],
            cwd=work_dir,
            capture_output=True,
            text=True,
        )
        if run.returncode == 0:
            break
        last_err = (run.stderr or run.stdout)[-900:]
        print(f"  [build.py retry {attempt}/2]: {last_err}")
    else:
        raise RuntimeError(f"3D skill render failed: {last_err}")

    mp4s = [p for p in skills_repo.rglob("*.mp4") if "node_modules" not in p.parts]
    if not mp4s:
        raise RuntimeError("No MP4 created by build.py")
    return max(mp4s, key=lambda p: p.stat().st_mtime)


async def main() -> int:
    niche = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in ("girls", "animals") else "animals"
    topic_arg = sys.argv[2] if len(sys.argv) > 2 else "auto"

    storage_root = Path(os.getenv("STORAGE_ROOT", "./local_storage")).resolve()
    skills_repo = Path(os.getenv("ANIM_SKILLS_DIR", "/tmp/claude-animation-skills")).resolve()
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
        print(f"[1/5] Autonomous Director brainstorming & scoring for channel {brand_row['channel_handle']}...")
        plan = await director.brainstorm_and_select(
            niche=niche,  # type: ignore[arg-type]
            brand_profile=dict(brand_row),
            character_name=brand_row["char_name"],
            character_prompt=brand_row["character_prompt"],
            recent_titles=recent_titles,
            forced_topic=topic_arg,
        )
        print(
            f"  Selected: '{plan.idea_title}' | Score={plan.score_total} ({plan.score_status}) | "
            f"Mood={plan.mood} | Skill={plan.skill_name}"
        )

        # Сохраняем идею и оценку в БД для предотвращения повторов в будущем
        async with pool.acquire() as conn:
            idea_id = await conn.fetchval(
                """
                INSERT INTO ideas (niche_id, title, category, concept, dedup_hash, status)
                VALUES ($1, $2, $3, $4, $5, $6)
                ON CONFLICT (dedup_hash) DO UPDATE SET title = EXCLUDED.title
                RETURNING id
                """,
                brand_row["niche_id"],
                plan.idea_title,
                plan.idea_category,
                plan.idea_concept,
                plan.dedup_hash,
                plan.score_status if plan.score_status != "rejected" else "experimental",
            )

        editorial = EditorialEngine(router)
        print("[2/5] Generating situational script & camera storyboard...")
        enriched_topic = (
            f"{plan.idea_title} — {plan.idea_concept}. "
            f"Mood: {plan.mood}. Lighting: {plan.lighting_rig}. Pacing: {plan.pacing}."
        )
        script = await editorial.generate_script(
            niche=niche,  # type: ignore[arg-type]
            character_name=plan.character_name,
            character_prompt=plan.character_prompt,
            topic=enriched_topic,
            model="claude-haiku-4-5",
        )

        job_dir = storage_root / "jobs" / "autonomous_run"
        job_dir.mkdir(parents=True, exist_ok=True)
        (job_dir / "director_plan.json").write_text(json.dumps(plan.__dict__, indent=2), encoding="utf-8")

        print("[3/5] Synthesizing consistent channel voiceover via Kokoro-82M...")
        voice = brand_row["voice_profile"].get("kokoro_voice", "am_adam")
        tts_resp = await router.run_tts(
            TTSRequest(text=script.voiceover, voice=voice, speed=float(brand_row["voice_profile"].get("speed", 1.0))),
            scope=niche,  # type: ignore[arg-type]
        )
        fixed_wav, measured_sec = normalize_streamed_wav(tts_resp.audio_bytes)
        audio_path = job_dir / "voiceover.wav"
        audio_path.write_bytes(fixed_wav)
        total_sec = min(45.0, max(8.0, measured_sec))

        per_scene = total_sec / len(script.scenes)
        subtitles = []
        cursor = 0.0
        for s in script.scenes:
            subtitles.append(
                {
                    "text": s.spoken_line,
                    "startSec": round(cursor + 0.1, 2),
                    "endSec": round(cursor + per_scene - 0.1, 2),
                }
            )
            cursor += per_scene

        print(f"[4/5] Rendering 3D animated scenes ({plan.skill_name}) in channel palette {plan.palette['primary_hex']}...")
        skill_work = skills_repo / "work_out"
        skill_work.mkdir(parents=True, exist_ok=True)
        raw_3d_mp4 = await render_3d_skill_with_brand(
            router=router,
            plan=plan,
            script_payload=script.model_dump(),
            niche=niche,
            skills_repo=skills_repo,
            work_dir=skill_work,
        )

        print("[5/5] Branding MP4 with @handle, dynamic channel captions, Kokoro audio & -14 LUFS...")
        ass_path = job_dir / "channel_brand.ass"
        build_channel_ass(ass_path, script.hook, plan.channel_handle, plan.palette["primary_hex"], subtitles)

        renders_dir = storage_root / "renders"
        renders_dir.mkdir(parents=True, exist_ok=True)
        final_mp4 = renders_dir / f"channel_{niche}_{plan.skill_name}.mp4"

        # Проверяем, есть ли в 3D-видео встроенный звук SFX
        probe_audio = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(raw_3d_mp4)],
            capture_output=True,
            text=True,
        )
        has_raw_audio = "audio" in probe_audio.stdout

        if has_raw_audio:
            filter_complex = (
                f"[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,ass={ass_path}[vout];"
                "[0:a]volume=0.20[sfx];[1:a]volume=1.0[vo];[sfx][vo]amix=inputs=2:duration=shortest,loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
            )
        else:
            filter_complex = (
                f"[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,ass={ass_path}[vout];"
                "[1:a]apad=pad_dur=0.4,loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
            )

        subprocess.run(
            [
                "ffmpeg", "-y",
                "-stream_loop", "-1", "-i", str(raw_3d_mp4),
                "-i", str(audio_path),
                "-t", f"{total_sec:.2f}",
                "-filter_complex", filter_complex,
                "-map", "[vout]", "-map", "[aout]",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "18",
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                str(final_mp4),
            ],
            check=True,
        )
        print(f"SUCCESS: Channel episode ready -> {final_mp4}")
        return 0
    finally:
        await pool.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))