import React from "react";
import { AbsoluteFill, Audio, Img, Sequence, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import type { SceneAssetInput, StoryProps, SubtitleWord } from "./types";

const FONT = "Liberation Sans, DejaVu Sans, sans-serif";
const MUSIC_VOLUME = 0.22;

// Один кадр: медленное движение камеры, без рамок и иконок.
const Shot: React.FC<{ scene: SceneAssetInput }> = ({ scene }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const total = Math.max(1, Math.round(scene.durationSec * fps));
  const t = Math.min(1, frame / total);
  const lerp = (a: number, b: number) => a + (b - a) * t;

  const scale = scene.motionPreset === "zoom_out" ? lerp(1.16, 1.02) : lerp(1.02, 1.16);
  const x = scene.motionPreset === "pan_left" ? lerp(28, -28) : scene.motionPreset === "pan_right" ? lerp(-28, 28) : 0;
  const flash = interpolate(frame, [0, 4], [0.3, 0], { extrapolateRight: "clamp" });

  return (
    <AbsoluteFill style={{ backgroundColor: "#000", overflow: "hidden" }}>
      <AbsoluteFill style={{ transform: `scale(${scale}) translateX(${x}px)` }}>
        <Img src={scene.imageUrl} style={{ width: "100%", height: "100%", objectFit: "cover" }} />
      </AbsoluteFill>
      <AbsoluteFill
        style={{
          background:
            "linear-gradient(180deg, rgba(0,0,0,0.45) 0%, rgba(0,0,0,0) 22%, rgba(0,0,0,0) 55%, rgba(0,0,0,0.7) 100%)",
        }}
      />
      <AbsoluteFill style={{ backgroundColor: `rgba(255,255,255,${flash})` }} />
    </AbsoluteFill>
  );
};

// Подписи по 2 слова, крупно, с чёрной обводкой. Активное слово подсвечивается цветом канала.
const paginate = (words: SubtitleWord[]): SubtitleWord[][] => {
  const pages: SubtitleWord[][] = [];
  let page: SubtitleWord[] = [];
  for (const w of words) {
    const len = page.reduce((n, p) => n + p.text.length + 1, 0);
    if (page.length === 2 || (page.length > 0 && len + w.text.length > 16)) {
      pages.push(page);
      page = [];
    }
    page.push(w);
  }
  if (page.length) pages.push(page);
  return pages;
};

const Captions: React.FC<{ words: SubtitleWord[]; accent: string }> = ({ words, accent }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const sec = frame / fps;
  const page = paginate(words).find((p) => sec >= p[0].startSec && sec < p[p.length - 1].endSec + 0.25);
  if (!page) return null;
  const activeIdx = page.reduce((best, w, i) => (sec >= w.startSec ? i : best), 0);
  return (
    <div
      style={{
        position: "absolute",
        bottom: 420,
        left: 64,
        right: 160,
        display: "flex",
        flexWrap: "wrap",
        justifyContent: "center",
        gap: "12px 16px",
      }}
    >
      {page.map((w, i) => {
        const on = i === activeIdx;
        return (
          <span
            key={`${w.startSec}-${w.text}`}
            style={{
              fontFamily: FONT,
              fontSize: on ? 80 : 72,
              fontWeight: 900,
              textTransform: "uppercase",
              color: on ? "#09090B" : "#FFFFFF",
              backgroundColor: on ? accent : "transparent",
              padding: on ? "4px 14px" : "4px 4px",
              borderRadius: 12,
              textShadow: on ? "none" : "0 6px 18px rgba(0,0,0,0.95)",
              WebkitTextStroke: on ? "0px" : "7px #000",
              paintOrder: "stroke fill",
              lineHeight: 1.15,
            }}
          >
            {w.text}
          </span>
        );
      })}
    </div>
  );
};

export const StoryVideo: React.FC<StoryProps> = ({ hookText, handle, accentHex, scenes, words, audioUrl }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const sec = frame / fps;

  const pop = spring({ frame, fps, config: { damping: 12, stiffness: 180 } });
  const hookOpacity = interpolate(sec, [0, 0.2, 2.4, 2.9], [0, 1, 1, 0], { extrapolateRight: "clamp" });
  const progress = Math.min(100, (frame / Math.max(1, durationInFrames)) * 100);

  // Музыка: короткий вход, тихая середина, плавный выход в конце.
  const musicVolume = (f: number) => {
    const s = f / fps;
    const total = durationInFrames / fps;
    return interpolate(s, [0, 1, total - 1.5, total], [0, MUSIC_VOLUME, MUSIC_VOLUME, 0], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });
  };

  let cursor = 0;
  return (
    <AbsoluteFill style={{ backgroundColor: "#000" }}>
      {scenes.map((scene) => {
        const from = cursor;
        const dur = Math.max(1, Math.round(scene.durationSec * fps));
        cursor += dur;
        return (
          <Sequence key={scene.sceneId} from={from} durationInFrames={dur}>
            <Shot scene={scene} />
          </Sequence>
        );
      })}

      <div
        style={{
          position: "absolute",
          top: 250,
          left: 64,
          right: 150,
          opacity: hookOpacity,
          transform: `scale(${0.85 + 0.15 * pop})`,
          fontFamily: FONT,
          fontSize: 66,
          fontWeight: 900,
          textAlign: "center",
          textTransform: "uppercase",
          color: accentHex,
          textShadow: "0 8px 24px rgba(0,0,0,0.98), 0 2px 6px #000",
          lineHeight: 1.1,
        }}
      >
        {hookText}
      </div>

      <Captions words={words} accent={accentHex} />

      <div style={{ position: "absolute", top: 90, left: 48, right: 48, height: 8, borderRadius: 999, backgroundColor: "rgba(255,255,255,0.22)", overflow: "hidden" }}>
        <div style={{ width: `${progress}%`, height: "100%", backgroundColor: accentHex }} />
      </div>

      <div style={{ position: "absolute", top: 110, left: 48, fontFamily: FONT, fontSize: 34, fontWeight: 700, color: "rgba(255,255,255,0.85)" }}>
        {handle}
      </div>

      {audioUrl ? <Audio src={audioUrl} volume={musicVolume} /> : null}
    </AbsoluteFill>
  );
};
