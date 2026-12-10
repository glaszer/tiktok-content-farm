import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { validateRenderedMp4 } from "./validate_mp4.mjs";

function toAssTime(seconds) {
  const safe = Math.max(0, seconds);
  const h = Math.floor(safe / 3600);
  const m = Math.floor((safe % 3600) / 60);
  const s = Math.floor(safe % 60);
  const cs = Math.floor((safe - Math.floor(safe)) * 100);
  return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}.${String(cs).padStart(2, "0")}`;
}

function escapeAssText(text) {
  return String(text || "")
    .replace(/\\/g, "\\\\")
    .replace(/\{/g, "(")
    .replace(/\}/g, ")")
    .replace(/\r?\n/g, "\\N");
}

function resolveStoragePath(rawPath, storageRoot) {
  if (!rawPath) return rawPath;
  if (rawPath.startsWith("/storage/")) {
    return path.join(storageRoot, rawPath.slice("/storage/".length));
  }
  return rawPath;
}

function buildAssSubtitles(props, outAssPath) {
  const header = `[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: HookStyle,Liberation Sans,58,&H00FFFFFF,&H000000FF,&H00101010,&HB409090B,-1,0,0,0,100,100,0,0,3,14,0,8,72,170,290,1
Style: SubStyle,Liberation Sans,62,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5,3,2,72,170,420,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
`;
  const lines = [];
  if (props.hookText) {
    lines.push(`Dialogue: 1,0:00:00.10,0:00:03.00,HookStyle,,0,0,0,,${escapeAssText(props.hookText)}`);
  }
  for (const sub of props.subtitles || []) {
    lines.push(
      `Dialogue: 0,${toAssTime(sub.startSec)},${toAssTime(sub.endSec)},SubStyle,,0,0,0,,${escapeAssText(sub.text)}`
    );
  }
  fs.writeFileSync(outAssPath, header + lines.join("\n") + "\n", "utf-8");
}

function motionFilter(preset, frames) {
  const n = Math.max(2, frames);
  if (preset === "zoom_out") {
    return `zoompan=z='1.12-0.12*on/${n}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=${n}:s=1080x1920:fps=30`;
  }
  if (preset === "pan_left") {
    return `zoompan=z='1.10':x='(iw-iw/zoom)*(1-on/${n})':y='ih/2-(ih/zoom/2)':d=${n}:s=1080x1920:fps=30`;
  }
  if (preset === "pan_right") {
    return `zoompan=z='1.10':x='(iw-iw/zoom)*(on/${n})':y='ih/2-(ih/zoom/2)':d=${n}:s=1080x1920:fps=30`;
  }
  return `zoompan=z='1+0.12*on/${n}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=${n}:s=1080x1920:fps=30`;
}

function main() {
  const propsIdx = process.argv.indexOf("--props");
  const outIdx = process.argv.indexOf("--out");
  if (propsIdx === -1 || !process.argv[propsIdx + 1]) {
    throw new Error("Usage: node render_fast.mjs --props <props.json> --out <out.mp4>");
  }

  const storageRoot = process.env.STORAGE_ROOT || "/storage";
  const propsPath = resolveStoragePath(process.argv[propsIdx + 1], storageRoot);
  const props = JSON.parse(fs.readFileSync(propsPath, "utf-8"));
  const finalOut = outIdx !== -1 && process.argv[outIdx + 1]
    ? resolveStoragePath(process.argv[outIdx + 1], storageRoot)
    : path.join(storageRoot, "renders", "fast_render.mp4");

  const totalSec = (props.scenes || []).reduce((acc, s) => acc + Number(s.durationSec || 0), 0);
  if (totalSec <= 0 || totalSec > 90) {
    throw new Error(`Refusing invalid total video duration: ${totalSec}s`);
  }

  const workDir = path.join(storageRoot, "work_fast_render");
  fs.mkdirSync(workDir, { recursive: true });
  fs.mkdirSync(path.dirname(finalOut), { recursive: true });

  const assPath = path.join(workDir, "overlays.ass");
  buildAssSubtitles(props, assPath);

  const args = ["-y"];
  const filterParts = [];
  const concatInputs = [];

  props.scenes.forEach((scene, idx) => {
    const frames = Math.max(30, Math.round(scene.durationSec * 30));
    args.push("-i", resolveStoragePath(scene.imageUrl, storageRoot));
    const zp = motionFilter(scene.motionPreset, frames);
    filterParts.push(
      `[${idx}:v]scale=1620:2880:force_original_aspect_ratio=increase,crop=1620:2880,${zp},setsar=1[v${idx}]`
    );
    concatInputs.push(`[v${idx}]`);
  });

  const audioInputIdx = props.scenes.length;
  if (props.audioUrl) {
    args.push("-i", resolveStoragePath(props.audioUrl, storageRoot));
  } else {
    args.push("-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100");
  }

  filterParts.push(
    `${concatInputs.join("")}concat=n=${props.scenes.length}:v=1:a=0[vcat]`,
    `[vcat]ass=${assPath}[vout]`,
    `[${audioInputIdx}:a]apad=pad_dur=0.5,loudnorm=I=-14:TP=-1.5:LRA=11[aout]`
  );

  args.push(
    "-filter_complex",
    filterParts.join(";"),
    "-map",
    "[vout]",
    "-map",
    "[aout]",
    "-c:v",
    "libx264",
    "-pix_fmt",
    "yuv420p",
    "-preset",
    "veryfast",
    "-crf",
    "21",
    "-c:a",
    "aac",
    "-b:a",
    "192k",
    "-shortest",
    "-movflags",
    "+faststart",
    finalOut
  );

  execFileSync("ffmpeg", args, { stdio: "inherit" });
  const validation = validateRenderedMp4(finalOut);
  console.log(JSON.stringify({ status: "ok", engine: "ffmpeg_25d_lowmem", output: finalOut, validation }, null, 2));
}

main();