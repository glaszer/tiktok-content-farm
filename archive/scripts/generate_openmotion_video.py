import asyncio
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import wave

from backend.config import get_settings
from backend.database.migrate import apply_migrations
from backend.database.pool import create_db_pool
from backend.services.budget import BudgetController
from backend.services.director import DirectorEngine
from backend.services.screenplay import ScreenplayEngine, ScreenplayStructure
from providers.base import TTSRequest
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


def build_cinecode_hyperframes_html(
    plan: object,
    screenplay: ScreenplayStructure,
    subtitles: list[dict[str, object]],
    total_sec: float,
) -> str:
    palette = plan.palette  # type: ignore[attr-defined]
    bg_hex = palette.get("bg_hex", "#0B1020")
    primary_hex = palette.get("primary_hex", "#FDE047")
    secondary_hex = palette.get("secondary_hex", "#38BDF8")
    handle = plan.channel_handle  # type: ignore[attr-defined]
    hook = screenplay.hook_text.upper()

    beats_json = json.dumps([b.model_dump() for b in screenplay.beats], ensure_ascii=False)
    subtitles_json = json.dumps(subtitles, ensure_ascii=False)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>CineCode OpenMotion Video</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; user-select: none; }}
    body {{
      width: 1080px;
      height: 1920px;
      overflow: hidden;
      background: #060913;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Liberation Sans", sans-serif;
      position: relative;
    }}

    /* 3D Viewport & CineCode Camera Rig */
    #viewport {{
      width: 1080px;
      height: 1920px;
      perspective: 1200px;
      position: absolute;
      inset: 0;
      overflow: hidden;
    }}
    #camera-rig {{
      width: 100%;
      height: 100%;
      position: absolute;
      transform-style: preserve-3d;
      transform-origin: 50% 55%;
    }}

    /* Layer 1: Procedural Environment */
    #env-layer {{
      position: absolute;
      inset: -120px;
      background: radial-gradient(circle at 50% 25%, {secondary_hex}26 0%, {bg_hex} 65%);
    }}
    .wall-panel {{
      position: absolute;
      inset: 0;
      background: repeating-linear-gradient(90deg, rgba(255,255,255,0.015) 0px, rgba(255,255,255,0.015) 2px, transparent 2px, transparent 80px);
    }}
    .window-frame {{
      position: absolute;
      top: 280px;
      right: 120px;
      width: 320px;
      height: 520px;
      border: 8px solid rgba(255,255,255,0.12);
      border-radius: 24px;
      background: linear-gradient(180deg, #13203b 0%, #080d1a 100%);
      box-shadow: 0 0 80px {secondary_hex}33;
      overflow: hidden;
    }}
    .moon {{
      position: absolute;
      top: 40px;
      right: 50px;
      width: 90px;
      height: 90px;
      border-radius: 50%;
      background: #eef5ff;
      box-shadow: 0 0 45px #c8e0ff;
    }}
    .floor {{
      position: absolute;
      bottom: 0;
      left: 0;
      right: 0;
      height: 680px;
      background: linear-gradient(180deg, #111728 0%, #090c14 100%);
      border-top: 4px solid rgba(255,255,255,0.06);
    }}

    /* Layer 2: Animated Hero Character (Miso) */
    #hero-character {{
      position: absolute;
      bottom: 480px;
      left: 50%;
      transform: translateX(-50%);
      width: 620px;
      height: 640px;
      z-index: 10;
    }}

    /* Layer 3: Dynamic Cinematic Lighting */
    #lighting-overlay {{
      position: absolute;
      inset: 0;
      mix-blend-mode: screen;
      pointer-events: none;
      z-index: 15;
      background: radial-gradient(circle at 50% 65%, {primary_hex}33 0%, transparent 60%);
    }}

    /* UI Overlay: Top Progress & Brand */
    #ui-layer {{
      position: absolute;
      inset: 0;
      z-index: 50;
      pointer-events: none;
    }}
    #progress-track {{
      position: absolute;
      top: 80px;
      left: 64px;
      right: 64px;
      height: 10px;
      background: rgba(255,255,255,0.18);
      border-radius: 999px;
      overflow: hidden;
    }}
    #progress-bar {{
      width: 0%;
      height: 100%;
      background: {primary_hex};
    }}
    #channel-tag {{
      position: absolute;
      top: 115px;
      left: 64px;
      font-size: 30px;
      font-weight: 800;
      letter-spacing: 2px;
      color: rgba(255,255,255,0.7);
    }}

    /* Hook Headline */
    #hook-banner {{
      position: absolute;
      top: 200px;
      left: 64px;
      right: 64px;
      text-align: center;
    }}
    #hook-text {{
      display: inline-block;
      font-size: 66px;
      font-weight: 900;
      line-height: 1.1;
      text-transform: uppercase;
      color: {primary_hex};
      text-shadow: 0 8px 32px rgba(0,0,0,0.95);
    }}

    /* Kinetic Subtitles (CapCut style) */
    #captions-box {{
      position: absolute;
      bottom: 340px;
      left: 64px;
      right: 64px;
      display: flex;
      flex-wrap: wrap;
      justify-content: center;
      gap: 12px 16px;
      min-height: 140px;
      text-align: center;
    }}
    .sub-word {{
      font-size: 68px;
      font-weight: 900;
      text-transform: uppercase;
      color: #FFFFFF;
      padding: 4px 14px;
      border-radius: 12px;
      text-shadow: 0 6px 20px rgba(0,0,0,0.95);
    }}
    .sub-word.pop {{
      background: {primary_hex};
      color: #09090B;
      text-shadow: none;
      transform: scale(1.08);
    }}
  </style>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/gsap/3.12.5/gsap.min.js"></script>
</head>
<body>
  <div id="viewport">
    <div id="camera-rig">
      <div id="env-layer">
        <div class="wall-panel"></div>
        <div class="window-frame">
          <div class="moon"></div>
        </div>
        <div class="floor"></div>
      </div>

      <!-- Hero Character: Miso (Multi-part animated SVG) -->
      <div id="hero-character">
        <svg viewBox="0 0 500 520" width="100%" height="100%">
          <defs>
            <radialGradient id="bodyShade" cx="40%" cy="40%" r="60%">
              <stop offset="0%" stopColor="#D4D9E2" />
              <stop offset="100%" stopColor="#8A93A6" />
            </radialGradient>
            <radialGradient id="eyeAmber" cx="35%" cy="35%" r="65%">
              <stop offset="0%" stopColor="#FFDE59" />
              <stop offset="70%" stopColor="#FF914D" />
              <stop offset="100%" stopColor="#B25000" />
            </radialGradient>
          </defs>

          <!-- Tail with dynamic wag -->
          <path id="cat-tail" d="M120 440 C 60 420, 40 330, 80 290 C 95 275, 115 310, 95 340 C 75 370, 110 420, 150 440 Z" fill="#7C8597" />

          <!-- Body -->
          <ellipse id="cat-body" cx="250" cy="380" rx="145" ry="110" fill="url(#bodyShade)" />
          <!-- Chest fluff -->
          <ellipse cx="250" cy="350" rx="75" ry="65" fill="#E6EAF2" />

          <!-- Paws -->
          <ellipse cx="190" cy="460" rx="36" ry="24" fill="#BAC1D0" />
          <ellipse cx="310" cy="460" rx="36" ry="24" fill="#BAC1D0" />

          <!-- Head group (can tilt/bob) -->
          <g id="cat-head">
            <!-- Ears -->
            <polygon id="ear-left" points="140,190 180,80 230,160" fill="#7C8597" />
            <polygon points="155,175 185,105 215,155" fill="#FFB4C8" />
            <polygon id="ear-right" points="360,190 320,80 270,160" fill="#7C8597" />
            <polygon points="345,175 315,105 285,155" fill="#FFB4C8" />

            <!-- Face oval -->
            <ellipse cx="250" cy="220" rx="135" ry="105" fill="url(#bodyShade)" />

            <!-- Big Copper-Amber Eyes -->
            <g id="eyes-group">
              <ellipse cx="195" cy="205" rx="28" ry="32" fill="url(#eyeAmber)" />
              <ellipse id="pupil-left" cx="195" cy="205" rx="10" ry="24" fill="#1A1C23" />
              <circle cx="188" cy="195" r="7" fill="#FFFFFF" />

              <ellipse cx="305" cy="205" rx="28" ry="32" fill="url(#eyeAmber)" />
              <ellipse id="pupil-right" cx="305" cy="205" rx="10" ry="24" fill="#1A1C23" />
              <circle cx="298" cy="195" r="7" fill="#FFFFFF" />
            </g>

            <!-- Snout & Nose -->
            <ellipse cx="250" cy="245" rx="34" ry="22" fill="#E6EAF2" />
            <polygon points="250,240 242,232 258,232" fill="#FF8DA1" />
            <path d="M250 240 L250 248 M250 248 Q242 254 234 250 M250 248 Q258 254 266 250" stroke="#5A6273" stroke-width="3" fill="none" stroke-linecap="round" />

            <!-- Whiskers -->
            <path d="M180 242 L110 236 M180 248 L105 252 M180 254 L115 268" stroke="#E6EAF2" stroke-width="2.5" stroke-linecap="round" />
            <path d="M320 242 L390 236 M320 248 L395 252 M320 254 L385 268" stroke="#E6EAF2" stroke-width="2.5" stroke-linecap="round" />
          </g>
        </svg>
      </div>

      <div id="lighting-overlay"></div>
    </div>
  </div>

  <div id="ui-layer">
    <div id="progress-track"><div id="progress-bar"></div></div>
    <div id="channel-tag">{handle}</div>
    <div id="hook-banner"><div id="hook-text">{hook}</div></div>
    <div id="captions-box"></div>
  </div>

  <audio id="audio" src="voiceover.wav" preload="auto"></audio>

  <script>
    const totalSec = {total_sec:.2f};
    const beats = {beats_json};
    const subtitles = {subtitles_json};

    const tl = gsap.timeline({{ paused: true }});

    // 1. Top progress bar
    tl.to("#progress-bar", {{ width: "100%", duration: totalSec, ease: "none" }}, 0);

    // 2. Hook animation
    tl.from("#hook-text", {{ scale: 0.8, opacity: 0, duration: 0.35, ease: "back.out(2)" }}, 0);
    tl.to("#hook-text", {{ opacity: 0, scale: 0.9, duration: 0.35 }}, 2.8);

    // 3. Continuous Organic Breathing & Tail Wag
    gsap.to("#cat-body", {{ scaleY: 1.04, scaleX: 0.98, duration: 1.6, repeat: -1, yoyo: true, ease: "sine.inOut" }});
    gsap.to("#cat-tail", {{ rotation: 12, transformOrigin: "120px 440px", duration: 1.2, repeat: -1, yoyo: true, ease: "sine.inOut" }});

    // 4. CineCode Camera Choreography & Beat Storytelling
    let curTime = 0.0;
    beats.forEach((b, idx) => {{
      const beatDur = totalSec * b.duration_ratio;

      // CineCode Camera Rig movements
      if (b.camera_move === "crash_zoom_dutch") {{
        tl.to("#camera-rig", {{ scale: 1.18, rotationZ: -4, x: 20, y: -40, duration: 0.45, ease: "power3.out" }}, curTime);
      }} else if (b.camera_move === "suspense_slow_dolly") {{
        tl.to("#camera-rig", {{ scale: 1.26, rotationZ: 0, x: -30, y: -80, duration: beatDur, ease: "power1.inOut" }}, curTime);
      }} else if (b.camera_move === "reaction_shake_whip") {{
        // Shake sequence
        tl.to("#camera-rig", {{ x: "+=35", duration: 0.08, repeat: 5, yoyo: true, ease: "none" }}, curTime);
        tl.to("#camera-rig", {{ scale: 1.35, rotationZ: 5, y: -90, duration: 0.35, ease: "back.out(2.5)" }}, curTime + 0.4);
      }} else {{ // hero_settle_wide
        tl.to("#camera-rig", {{ scale: 1.05, rotationZ: 0, x: 0, y: 0, duration: 0.8, ease: "power2.out" }}, curTime);
      }}

      // Character expressions per beat
      if (b.character_expression === "wide_pupil_shock") {{
        tl.to(["#pupil-left", "#pupil-right"], {{ rx: 24, ry: 28, duration: 0.15 }}, curTime);
        tl.to("#ear-left", {{ rotation: -18, transformOrigin: "180px 160px", duration: 0.2 }}, curTime);
        tl.to("#ear-right", {{ rotation: 18, transformOrigin: "320px 160px", duration: 0.2 }}, curTime);
      }} else if (b.character_expression === "sneaky_crouch") {{
        tl.to("#hero-character", {{ y: 40, scaleX: 1.05, duration: 0.5 }}, curTime);
      }} else if (b.character_expression === "smug_purr") {{
        tl.to("#hero-character", {{ y: 0, scaleX: 1.0, duration: 0.5 }}, curTime);
        tl.to(["#pupil-left", "#pupil-right"], {{ rx: 6, ry: 26, duration: 0.3 }}, curTime);
      }}

      // Lighting shifts per beat
      if (b.lighting_mood === "flicker_suspense") {{
        tl.to("#lighting-overlay", {{ opacity: 0.2, duration: 0.1, repeat: 3, yoyo: true }}, curTime);
      }} else if (b.lighting_mood === "warm_burst") {{
        tl.to("#lighting-overlay", {{ opacity: 0.85, duration: 0.2 }}, curTime);
      }} else {{
        tl.to("#lighting-overlay", {{ opacity: 0.5, duration: 0.5 }}, curTime);
      }}

      curTime += beatDur;
    }});

    // 5. Kinetic Word-by-Word Subtitles
    const captionsBox = document.getElementById("captions-box");
    subtitles.forEach((sub, sIdx) => {{
      const words = String(sub.text || "").trim().split(/\\s+/);
      const span = Math.max(0.25, sub.endSec - sub.startSec);
      const step = span / words.length;

      tl.call(() => {{
        captionsBox.innerHTML = words.map((w, wIdx) => `<span class="sub-word" id="sw-${{sIdx}}-${{wIdx}}">${{w}}</span>`).join("");
      }}, null, sub.startSec);

      words.forEach((_, wIdx) => {{
        const wordTime = sub.startSec + wIdx * step;
        tl.call(() => {{
          document.querySelectorAll(".sub-word").forEach(el => el.classList.remove("pop"));
          const activeEl = document.getElementById(`sw-${{sIdx}}-${{wIdx}}`);
          if (activeEl) activeEl.classList.add("pop");
        }}, null, wordTime);
      }});

      tl.call(() => {{
        captionsBox.innerHTML = "";
      }}, null, sub.endSec);
    }});

    // Expose for HyperFrames
    window.__timelines = [tl];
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
        print(f"[1/4] Director: Brainstorming story for {brand_row['channel_handle']}...")
        plan = await director.brainstorm_and_select(
            niche=niche,  # type: ignore[arg-type]
            brand_profile=dict(brand_row),
            character_name=brand_row["char_name"],
            character_prompt=brand_row["character_prompt"],
            recent_titles=recent_titles,
            forced_topic=topic_arg,
        )
        print(f"  Idea: '{plan.idea_title}' | Mood: {plan.mood} | Score: {plan.score_total}")

        # 4-Beat Screenplay Engine
        print("[2/4] Agent-Screenplay: Directing 4-beat retention structure & CineCode moves...")
        screenplay_engine = ScreenplayEngine(router)
        screenplay = await screenplay_engine.generate_beat_screenplay(
            topic=plan.idea_title,
            niche=niche,
            character_name=plan.character_name,
            character_prompt=plan.character_prompt,
            channel_handle=plan.channel_handle,
        )

        job_dir = storage_root / "jobs" / "openmotion_run"
        job_dir.mkdir(parents=True, exist_ok=True)

        print("[3/4] Synthesizing Kokoro voiceover...")
        voice = brand_row["voice_profile"].get("kokoro_voice", "am_adam")
        tts_resp = await router.run_tts(
            TTSRequest(text=screenplay.full_voiceover, voice=voice, speed=float(brand_row["voice_profile"].get("speed", 1.02))),
            scope=niche,  # type: ignore[arg-type]
        )
        fixed_wav, total_sec = normalize_streamed_wav(tts_resp.audio_bytes)
        audio_path = job_dir / "voiceover.wav"
        audio_path.write_bytes(fixed_wav)
        total_sec = min(40.0, max(8.0, total_sec))
        print(f"  Duration: {total_sec:.2f}s")

        # Subtitles
        subtitles = []
        cur_sec = 0.0
        for b in screenplay.beats:
            dur = total_sec * b.duration_ratio
            subtitles.append({
                "text": b.spoken_line,
                "startSec": round(cur_sec + 0.1, 2),
                "endSec": round(cur_sec + dur - 0.1, 2),
            })
            cur_sec += dur

        comp_dir = job_dir / "composition"
        comp_dir.mkdir(parents=True, exist_ok=True)
        html_code = build_cinecode_hyperframes_html(plan, screenplay, subtitles, total_sec)
        (comp_dir / "index.html").write_text(html_code, encoding="utf-8")
        shutil.copy2(audio_path, comp_dir / "voiceover.wav")

        print("[4/4] HyperFrames composition compiled! Rendering 1080x1920 MP4...")
        renders_dir = storage_root / "renders"
        renders_dir.mkdir(parents=True, exist_ok=True)
        raw_mp4 = comp_dir / "raw_hyperframes.mp4"
        final_mp4 = renders_dir / f"openmotion_{niche}_cinecode.mp4"

        render_cmd = [
            "npx", "hyperframes", "render",
            str(comp_dir),
            "--output", str(raw_mp4),
            "--fps", "30",
            "--width", "1080",
            "--height", "1920",
        ]
        run_res = subprocess.run(render_cmd, capture_output=True, text=True)
        print(run_res.stdout[-600:])
        if run_res.returncode != 0:
            print(f"HyperFrames stderr:\n{run_res.stderr[-600:]}")
            raise RuntimeError(f"HyperFrames render failed: {run_res.returncode}")

        # Сведение звука под -14 LUFS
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
        print(f"SUCCESS: CineCode OpenMotion video ready -> {final_mp4} ({final_mp4.stat().st_size} bytes)")
        return 0
    finally:
        await pool.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))