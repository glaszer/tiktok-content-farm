import React from "react";
import { AbsoluteFill, Audio, Img, Sequence, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import type { SceneAssetInput, SubtitleWord } from "./types";

export type StoryProps = {
  hookText: string;
  handle: string;
  accentHex: string;
  scenes: SceneAssetInput[];
  words: SubtitleWord[];
  audioUrl?: string;
};

const FONT = "Liberation Sans, DejaVu Sans, sans-serif";
const SHADOW = "0 6px 18px rgba(0,0,0,0.95), 0 0 6px #000";

const Shot: React.FC<{ scene: SceneAssetInput; frames: number }> = ({ scene, frames }) => {
  const t = useCurrentFrame() / Math.max(1, frames);
  const mix = (a: number, b: number) => interpolate(t, [0, 1], [a, b], { extrapolateRight: "clamp" });
  const preset = scene.motionPreset;
  const scale = preset === "zoom_out" ? mix(1.18, 1.05) : preset === "zoom_in" ? mix(1.04, 1.17) : 1.12;
  const x = preset === "pan_left" ? mix(30, -30) : preset === "pan_right" ? mix(-30, 30) : 0;
  return (
    <AbsoluteFill style={{ overflow: "hidden" }}>
      <Img src={scene.imageUrl} style={{ width: "100%", height: "100%", objectFit: "cover", transform: `scale(${scale}) translateX(${x}px)` }} />
      <AbsoluteFill style={{ background: "linear-gradient(180deg, rgba(0,0,0,0.4) 0%, transparent 22%, transparent 58%, rgba(0,0,0,0.55) 100%)" }} />
    </AbsoluteFill>
  );
};

// Короткие порции по 1-3 слова, чтобы субтитры не закрывали кадр
const paginate = (words: SubtitleWord[]): SubtitleWord[][] => {
  const pages: SubtitleWord[][] = [];
  let page: SubtitleWord[] = [];
  for (const w of words) {
    const length = page.reduce((n, p) => n + p.text.length + 1, 0);
    const prev = page[page.length - 1];
    if (prev && (page.length === 3 || length + w.text.length > 18 || /[.!?:]$/.test(prev.text))) {
      pages.push(page);
      page = [];
    }
    page.push(w);
  }
  if (page.length) pages.push(page);
  return pages;
};

export const StoryVideo: React.FC<StoryProps> = ({ hookText, handle, accentHex, scenes, words, audioUrl }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const sec = frame / fps;
  const pages = paginate(words);
  const page = pages.find((p, i) => sec >= p[0].startSec && sec < Math.min(pages[i + 1]?.[0].startSec ?? Infinity, p[p.length - 1].endSec + 0.4));
  const active = page?.filter((w) => sec >= w.startSec).pop();
  const pop = spring({ frame, fps, config: { damping: 12, stiffness: 180 } });
  const hookOpacity = interpolate(frame, [fps * 2, fps * 2.4], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  let from = 0;

  return (
    <AbsoluteFill style={{ backgroundColor: "#000", fontFamily: FONT, fontWeight: 900 }}>
      {scenes.map((scene) => {
        const frames = Math.round(scene.durationSec * fps);
        const start = from;
        from += frames;
        return (
          <Sequence key={scene.sceneId} from={start} durationInFrames={frames}>
            <Shot scene={scene} frames={frames} />
          </Sequence>
        );
      })}
      <div style={{ position: "absolute", top: 120, left: 60, fontSize: 30, color: "rgba(255,255,255,0.7)", textShadow: SHADOW }}>{handle}</div>
      <div style={{ position: "absolute", top: 240, left: 70, right: 150, textAlign: "center", fontSize: 78, lineHeight: 1.1, textTransform: "uppercase", color: accentHex, textShadow: SHADOW, opacity: hookOpacity, transform: `scale(${0.9 + 0.1 * pop})` }}>
        {hookText}
      </div>
      <div style={{ position: "absolute", bottom: 440, left: 70, right: 150, display: "flex", flexWrap: "wrap", justifyContent: "center", columnGap: 22, fontSize: 80, lineHeight: 1.15, textTransform: "uppercase", textShadow: SHADOW }}>
        {page?.map((w) => (
          <span key={w.startSec} style={{ color: w === active ? accentHex : "#FFF" }}>{w.text}</span>
        ))}
      </div>
      {audioUrl ? <Audio src={audioUrl} /> : null}
    </AbsoluteFill>
  );
};
