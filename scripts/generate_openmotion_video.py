import asyncio
import html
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


def extract_json(raw: str) -> str:
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, flags=re.DOTALL)
    if m:
        return m.group(1)
    s, e = raw.find("{"), raw.rfind("}")
    return raw[s : e + 1] if s != -1 and e != -1 else raw


def build_hyperframes_html(
    plan: object,
    script: object,
    subtitles: list[dict[str, object]],
    total_sec: float,
    visual_spec: dict[str, object],
) -> str:
    palette = plan.palette  # type: ignore[attr-defined]
    bg_hex = palette.get("bg_hex", "#0B1020")
    primary_hex = palette.get("primary_hex", "#FDE047")
    secondary_hex = palette.get("secondary_hex", "#38BDF8")
    text_hex = palette.get("text_hex", "#FFFFFF")
    handle = plan.channel_handle  # type: ignore[attr-defined]
    hook = html.escape(script.hook.upper())  # type: ignore[attr-defined]

    scenes_data = []
    num_scenes = len(script.scenes)  # type: ignore[attr-defined]
    per_scene = total_sec / max(1, num_scenes)

    icons = visual_spec.get("icons", ["alert", "search", "run", "gift"])

    for i, s in enumerate(script.scenes):  # type: ignore[attr-defined]
        scenes_data.append(
            {
                "index": i + 1,
                "start": round(i * per_scene, 2),
                "duration": round(per_scene, 2),
                "end": round((i + 1) * per_scene, 2),
                "action": html.escape(s.action),
                "icon": icons[i % len(icons)],
            }
        )

    # Сериализуем данные для внедрения в GSAP
    scenes_json = json.dumps(scenes_data, ensure_ascii=False)
    subtitles_json = json.dumps(subtitles, ensure_ascii=False).replace("<", "\\u003c")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>OpenMotion Video</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; user-select: none; }}
    body {{ width: 1080px; height: 1920px; overflow: hidden; }}
    #root {{
      width: 1080px;
      height: 1920px;
      overflow: hidden;
      background: radial-gradient(circle at 30% 20%, {secondary_hex}22 0%, {bg_hex} 70%), {bg_hex};
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Liberation Sans", sans-serif;
      color: {text_hex};
      position: relative;
    }}
    /* Top Progress Bar */
    #progress-track {{
      position: absolute;
      top: 80px;
      left: 60px;
      right: 60px;
      height: 10px;
      background: rgba(255, 255, 255, 0.15);
      border-radius: 999px;
      overflow: hidden;
      z-index: 50;
    }}
    #progress-bar {{
      width: 0%;
      height: 100%;
      background: {primary_hex};
      border-radius: 999px;
    }}
    /* Channel Handle Badge */
    #channel-badge {{
      position: absolute;
      top: 120px;
      left: 60px;
      font-size: 32px;
      font-weight: 800;
      color: rgba(255, 255, 255, 0.6);
      letter-spacing: 2px;
      z-index: 50;
    }}
    /* Hook Card */
    #hook-container {{
      position: absolute;
      top: 220px;
      left: 60px;
      right: 60px;
      text-align: center;
      z-index: 50;
    }}
    #hook-title {{
      display: inline-block;
      font-size: 68px;
      font-weight: 900;
      line-height: 1.1;
      text-transform: uppercase;
      color: {primary_hex};
      text-shadow: 0 10px 30px rgba(0, 0, 0, 0.9);
      padding: 10px 24px;
    }}
    /* Visual Stage */
    #stage {{
      position: absolute;
      top: 480px;
      left: 60px;
      right: 60px;
      height: 840px;
      display: flex;
      justify-content: center;
      align-items: center;
      z-index: 20;
    }}
    .scene-card {{
      position: absolute;
      width: 820px;
      height: 760px;
      background: rgba(18, 22, 38, 0.85);
      border: 3px solid {primary_hex};
      border-radius: 48px;
      box-shadow: 0 30px 100px {primary_hex}33;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 36px;
      padding: 48px;
      opacity: 0;
      transform: scale(0.85) translateY(60px);
    }}
    .scene-part-badge {{
      font-size: 26px;
      font-weight: 900;
      letter-spacing: 4px;
      color: {primary_hex};
      text-transform: uppercase;
    }}
    .scene-icon-wrap {{
      width: 260px;
      height: 260px;
      display: flex;
      justify-content: center;
      align-items: center;
    }}
    .scene-text {{
      font-size: 48px;
      font-weight: 900;
      text-align: center;
      line-height: 1.2;
      color: #FFFFFF;
    }}
    .sound-bars {{
      display: flex;
      gap: 10px;
      align-items: flex-end;
      height: 48px;
    }}
    .sound-bar {{
      width: 10px;
      height: 18px;
      background: {primary_hex};
      border-radius: 99px;
    }}
    /* Dynamic Kinetic Captions */
    #captions-box {{
      position: absolute;
      bottom: 380px;
      left: 60px;
      right: 60px;
      display: flex;
      flex-wrap: wrap;
      justify-content: center;
      gap: 14px 18px;
      z-index: 50;
      min-height: 160px;
    }}
    .caption-word {{
      font-size: 64px;
      font-weight: 900;
      text-transform: uppercase;
      color: #FFFFFF;
      padding: 4px 14px;
      border-radius: 14px;
      text-shadow: 0 6px 20px rgba(0, 0, 0, 0.95);
    }}
    .caption-line {{
      position: absolute;
      left: 0;
      right: 0;
      display: flex;
      flex-wrap: wrap;
      justify-content: center;
      gap: 14px 18px;
      visibility: hidden;
    }}
    /* Particle canvas */
    #particles-canvas {{
      position: absolute;
      inset: 0;
      z-index: 5;
      pointer-events: none;
    }}
  </style>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/gsap/3.12.5/gsap.min.js"></script>
</head>
<body>
  <div id="root" data-composition-id="main" data-start="0" data-duration="{total_sec:.2f}" data-width="1080" data-height="1920">
  <canvas id="particles-canvas" width="1080" height="1920"></canvas>

  <div id="progress-track"><div id="progress-bar"></div></div>
  <div id="channel-badge">{handle}</div>

  <div id="hook-container">
    <div id="hook-title">{hook}</div>
  </div>

  <div id="stage"></div>

  <div id="captions-box"></div>
  </div>

  <script>
    const totalSec = {total_sec:.2f};
    const scenes = {scenes_json};
    const subtitles = {subtitles_json};
    const primaryHex = "{primary_hex}";
    const secondaryHex = "{secondary_hex}";

    // 1. Рисуем карточки сцен
    const stage = document.getElementById("stage");
    scenes.forEach((s, idx) => {{
      const card = document.createElement("div");
      card.className = "scene-card";
      card.id = `card-${{idx}}`;

      let iconSvg = '';
      if (s.icon === "search") {{
        iconSvg = `<svg width="180" height="180" viewBox="0 0 24 24" fill="none" stroke="${{primaryHex}}" stroke-width="2.5" stroke-linecap="round"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35"/></svg>`;
      }} else if (s.icon === "alert" || s.icon === "shock") {{
        iconSvg = `<svg width="180" height="180" viewBox="0 0 24 24" fill="none" stroke="${{primaryHex}}" stroke-width="2.5" stroke-linecap="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>`;
      }} else if (s.icon === "run") {{
        iconSvg = `<svg width="180" height="180" viewBox="0 0 24 24" fill="none" stroke="${{primaryHex}}" stroke-width="2.5" stroke-linecap="round"><path d="M13 4a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z"/><path d="m5 18 4-4 2 2 5-6"/><path d="M9 14 7 24"/><path d="m14 10 3 3 4-2"/></svg>`;
      }} else {{
        iconSvg = `<svg width="180" height="180" viewBox="0 0 24 24" fill="none" stroke="${{primaryHex}}" stroke-width="2.5" stroke-linecap="round"><path d="M20 12V8H6a2 2 0 0 1-2-2c0-1.1.9-2 2-2h12v4"/><path d="M4 6v12c0 1.1.9 2 2 2h14v-4"/><path d="M18 12a2 2 0 0 0-2 2c0 1.1.9 2 2 2h4v-4h-4z"/></svg>`;
      }}

      card.innerHTML = `
        <div class="scene-part-badge">SCENE ${{s.index}} / ${{scenes.length}}</div>
        <div class="scene-icon-wrap">${{iconSvg}}</div>
        <div class="scene-text">${{s.action}}</div>
        <div class="sound-bars">
          ${{Array.from({{length: 12}}).map((_, b) => `<div class="sound-bar" style="height:${{14 + (b%5)*7}}px"></div>`).join("")}}
        </div>
      `;
      stage.appendChild(card);
    }});

    // 2. Строим seekable GSAP таймлайн для HyperFrames
    const tl = gsap.timeline({{ paused: true }});

    // Прогресс бар
    tl.to("#progress-bar", {{ width: "100%", duration: totalSec, ease: "none" }}, 0);

    // Анимация хука в начале
    tl.from("#hook-title", {{ scale: 0.8, opacity: 0, duration: 0.4, ease: "back.out(2)" }}, 0);
    tl.to("#hook-title", {{ opacity: 0, scale: 0.9, duration: 0.4 }}, 3.0);

    // Анимации карточек сцен
    scenes.forEach((s, idx) => {{
      const card = `#card-${{idx}}`;
      tl.to(card, {{ opacity: 1, scale: 1, y: 0, duration: 0.45, ease: "power3.out" }}, s.start);
      tl.to(card, {{ opacity: 0, scale: 1.08, y: -40, duration: 0.35, ease: "power2.in" }}, s.end - 0.35);
    }});

    // Кинетические субтитры: DOM строится заранее, видимость задаётся tl.set,
    // чтобы любой кадр корректно получался при перемотке
    const captionsBox = document.getElementById("captions-box");
    subtitles.forEach((sub) => {{
      const words = String(sub.text || "").trim().split(/\\s+/);
      const step = Math.max(0.25, sub.endSec - sub.startSec) / words.length;
      const line = document.createElement("div");
      line.className = "caption-line";
      captionsBox.appendChild(line);
      tl.set(line, {{ visibility: "visible" }}, sub.startSec);

      words.forEach((w, wIdx) => {{
        const el = document.createElement("span");
        el.className = "caption-word";
        el.textContent = w;
        line.appendChild(el);
        const at = sub.startSec + wIdx * step;
        tl.set(el, {{ backgroundColor: primaryHex, color: "#09090B", textShadow: "none" }}, at);
        tl.set(el, {{ backgroundColor: "transparent", color: "#FFFFFF", textShadow: "0 6px 20px rgba(0,0,0,0.95)" }}, at + step);
      }});

      tl.set(line, {{ visibility: "hidden" }}, sub.endSec);
    }});

    // 3. Частицы на Canvas
    const canvas = document.getElementById("particles-canvas");
    const ctx = canvas.getContext("2d");
    const particles = Array.from({{ length: 36 }}).map((_, i) => ({{
      x: (i * 97) % 1080,
      y: (i * 131) % 1920,
      radius: 3 + (i % 5) * 2,
      speed: 1.2 + (i % 4) * 0.8
    }}));

    function drawParticles(progress) {{
      ctx.clearRect(0, 0, 1080, 1920);
      ctx.fillStyle = primaryHex;
      particles.forEach(p => {{
        const curY = (p.y - progress * totalSec * p.speed * 60 + 19200) % 1920;
        ctx.globalAlpha = 0.22;
        ctx.beginPath();
        ctx.arc(p.x, curY, p.radius, 0, Math.PI * 2);
        ctx.fill();
      }});
    }}

    const clock = {{ p: 0 }};
    tl.to(clock, {{ p: 1, duration: totalSec, ease: "none", onUpdate: () => drawParticles(clock.p) }}, 0);
    drawParticles(0);

    // Регистрируем таймлайн под data-composition-id
    window.__timelines = window.__timelines || {{}};
    window.__timelines["main"] = tl;
  </script>
</body>
</html>"""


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

        print("[3/4] Generating visual spec via claude-haiku-4-5 (fast JSON)...")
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

        spec_prompt = f"""For a TikTok cartoon video about: "{plan.idea_title}" ({plan.mood}).
Story beats: {[s.action for s in script.scenes]}
Assign 1 icon keyword for each of the {len(script.scenes)} scenes from: ["alert", "search", "run", "box", "shock", "laugh"].
Return ONLY JSON: {{"icons": ["alert", "search", "run", "box"]}}"""

        spec_resp = await router.run_text(
            TextGenerationRequest(
                prompt=spec_prompt,
                system_prompt="Return ONLY compact JSON.",
                model="claude-haiku-4-5",
                max_tokens=200,
                temperature=0.2,
            ),
            scope=niche,  # type: ignore[arg-type]
        )
        try:
            visual_spec = json.loads(extract_json(spec_resp.text))
        except Exception:
            visual_spec = {"icons": ["alert", "search", "run", "box"]}

        comp_dir = job_dir / "composition"
        comp_dir.mkdir(parents=True, exist_ok=True)
        html_code = build_hyperframes_html(plan, script, subtitles, total_sec, visual_spec)
        (comp_dir / "index.html").write_text(html_code, encoding="utf-8")
        shutil.copy2(audio_path, comp_dir / "voiceover.wav")

        print("[4/4] HyperFrames composition ready! Rendering deterministic MP4...")
        renders_dir = storage_root / "renders"
        renders_dir.mkdir(parents=True, exist_ok=True)
        raw_mp4 = comp_dir / "raw_hyperframes.mp4"
        final_mp4 = renders_dir / f"openmotion_{niche}_{plan.skill_name}.mp4"

        # Рендеринг через HyperFrames CLI
        render_cmd = [
            "npx", "hyperframes", "render",
            str(comp_dir),
            "--output", str(raw_mp4),
            "--fps", "30",
        ]
        run_res = subprocess.run(render_cmd, capture_output=True, text=True)
        print(run_res.stdout[-800:])
        if run_res.returncode != 0:
            print(f"HyperFrames stderr:\n{run_res.stderr[-800:]}")
            raise RuntimeError(f"HyperFrames render failed with code {run_res.returncode}")

        # Сведение с голосом Kokoro под стандарт -14 LUFS
        print("  Multiplexing audio and normalizing -14 LUFS...")
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-i", str(raw_mp4),
                "-i", str(audio_path),
                "-t", f"{total_sec:.2f}",
                "-map", "0:v",
                "-map", "1:a",
                "-c:v", "copy",
                "-c:a", "aac",
                "-b:a", "192k",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                "-movflags", "+faststart",
                str(final_mp4),
            ],
            check=True,
            capture_output=True,
        )

        print(f"SUCCESS: OpenMotion episode ready -> {final_mp4} ({final_mp4.stat().st_size} bytes)")
        return 0
    finally:
        await pool.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))