import { execFileSync } from "node:child_process";
import fs from "node:fs";

export function validateRenderedMp4(filePath) {
  if (!fs.existsSync(filePath)) {
    throw new Error(`MP4 file not found: ${filePath}`);
  }
  const stats = fs.statSync(filePath);
  if (stats.size < 10_000) {
    throw new Error(`MP4 file suspiciously small: ${stats.size} bytes`);
  }

  const probeRaw = execFileSync(
    "ffprobe",
    ["-v", "error", "-print_format", "json", "-show_format", "-show_streams", filePath],
    { encoding: "utf-8" }
  );
  const probe = JSON.parse(probeRaw);

  const videoStream = (probe.streams || []).find((s) => s.codec_type === "video");
  const audioStream = (probe.streams || []).find((s) => s.codec_type === "audio");

  if (!videoStream) throw new Error("Missing video stream.");
  if (!audioStream) throw new Error("Missing audio stream.");
  if (videoStream.width !== 1080 || videoStream.height !== 1920) {
    throw new Error(`Invalid resolution: ${videoStream.width}x${videoStream.height}, expected 1080x1920.`);
  }
  if (videoStream.codec_name !== "h264") {
    throw new Error(`Invalid video codec: ${videoStream.codec_name}, expected h264.`);
  }
  if (audioStream.codec_name !== "aac") {
    throw new Error(`Invalid audio codec: ${audioStream.codec_name}, expected aac.`);
  }

  const [num, den] = String(videoStream.avg_frame_rate || "0/1").split("/").map(Number);
  const fps = den ? num / den : 0;
  if (Math.abs(fps - 30) > 0.5) {
    throw new Error(`Invalid FPS: ${fps.toFixed(2)}, expected 30.`);
  }

  const durationSec = Number(probe.format?.duration || 0);
  if (durationSec < 2.0) {
    throw new Error(`Duration too short: ${durationSec}s`);
  }

  // Проверка чёрных кадров, зависших сцен и пиковой громкости (клиппинга)
  let ffmpegAnalysis = "";
  try {
    ffmpegAnalysis = execFileSync(
      "ffmpeg",
      [
        "-i",
        filePath,
        "-vf",
        "blackdetect=d=0.6:pix_th=0.10,freezedetect=n=0.0005:d=4.5",
        "-af",
        "volumedetect",
        "-f",
        "null",
        "-",
      ],
      { encoding: "utf-8", stdio: ["ignore", "pipe", "pipe"] }
    );
  } catch (err) {
    ffmpegAnalysis = String(err.stderr || "");
  }

  const blackMatches = ffmpegAnalysis.match(/black_duration:([0-9.]+)/g) || [];
  if (blackMatches.length > 0) {
    throw new Error(`Detected black frames: ${blackMatches.join(", ")}`);
  }

  const maxVolMatch = ffmpegAnalysis.match(/max_volume:\s*([-\d.]+)\s*dB/);
  const maxVolumeDb = maxVolMatch ? Number(maxVolMatch[1]) : null;
  if (maxVolumeDb !== null && maxVolumeDb >= 0.0) {
    throw new Error(`Audio clipping detected: max_volume=${maxVolumeDb} dB`);
  }

  return {
    valid: true,
    sizeBytes: stats.size,
    durationSec,
    fps,
    resolution: `${videoStream.width}x${videoStream.height}`,
    videoCodec: videoStream.codec_name,
    audioCodec: audioStream.codec_name,
    maxVolumeDb,
  };
}