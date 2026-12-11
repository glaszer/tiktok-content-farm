import React from "react";
import {
  AbsoluteFill,
  Audio,
  Img,
  OffthreadVideo,
  Sequence,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import type { SceneAssetInput, SubtitleWord, TemplateId, TikTokVideoProps } from "./types";

const TEMPLATE_ACCENT: Record<TemplateId, string> = {
  CinematicStory: "#F59E0B",
  FastHookReveal: "#EF4444",
  CuteFunnyMoment: "#FDE047",
  PovStory: "#38BDF8",
  TransformationBeforeAfter: "#10B981",
};

const SceneLayer: React.FC<{ scene: SceneAssetInput }> = ({ scene }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const totalFrames = Math.max(1, Math.round(scene.durationSec * fps));

  const scale =
    scene.motionPreset === "zoom_out"
      ? interpolate(frame, [0, totalFrames], [1.16, 1.0], { extrapolateRight: "clamp" })
      : interpolate(frame, [0, totalFrames], [1.0, 1.16], { extrapolateRight: "clamp" });

  const translateX =
    scene.motionPreset === "pan_left"
      ? interpolate(frame, [0, totalFrames], [32, -32], { extrapolateRight: "clamp" })
      : scene.motionPreset === "pan_right"
      ? interpolate(frame, [0, totalFrames], [-32, 32], { extrapolateRight: "clamp" })
      : 0;

  const entryFlash = interpolate(frame, [0, 5], [0.35, 0], { extrapolateRight: "clamp" });

  return (
    <AbsoluteFill style={{ backgroundColor: "#09090B", overflow: "hidden" }}>
      <AbsoluteFill
        style={{
          transform: `scale(${scale}) translateX(${translateX}px)`,
        }}
      >
        {scene.videoUrl ? (
          <OffthreadVideo
            src={scene.videoUrl}
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
          />
        ) : (
          <Img
            src={scene.imageUrl}
            style={{
              width: "100%",
              height: "100%",
              objectFit: "cover",
              filter: "contrast(1.07) saturate(1.12)",
            }}
          />
        )}
      </AbsoluteFill>

      <AbsoluteFill
        style={{
          background:
            "radial-gradient(circle at 50% 45%, rgba(0,0,0,0) 45%, rgba(0,0,0,0.45) 100%), linear-gradient(180deg, rgba(0,0,0,0.45) 0%, rgba(0,0,0,0) 25%, rgba(0,0,0,0) 60%, rgba(0,0,0,0.72) 100%)",
        }}
      />

      {entryFlash > 0 && (
        <AbsoluteFill style={{ backgroundColor: `rgba(255,255,255,${entryFlash})` }} />
      )}
    </AbsoluteFill>
  );
};

const DynamicCaptions: React.FC<{ subtitles: SubtitleWord[]; accentColor: string }> = ({
  subtitles,
  accentColor,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const currentSec = frame / fps;

  const active = subtitles.find((s) => currentSec >= s.startSec && currentSec <= s.endSec);
  if (!active) return null;

  const words = active.text.trim().split(/\s+/).filter(Boolean);
  const segDuration = Math.max(0.2, active.endSec - active.startSec);
  const progress = Math.min(0.999, Math.max(0, (currentSec - active.startSec) / segDuration));
  const activeWordIdx = Math.floor(progress * words.length);
  const pop = spring({
    frame: Math.round((currentSec - active.startSec) * fps),
    fps,
    config: { damping: 12, stiffness: 220 },
  });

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
        transform: `scale(${0.92 + 0.08 * pop})`,
      }}
    >
      {words.map((word, idx) => {
        const isCurrent = idx === activeWordIdx;
        return (
          <span
            key={`${idx}-${word}`}
            style={{
              fontFamily: "Liberation Sans, DejaVu Sans, sans-serif",
              fontSize: isCurrent ? 74 : 66,
              fontWeight: 900,
              textTransform: "uppercase",
              color: isCurrent ? "#09090B" : "#FFFFFF",
              backgroundColor: isCurrent ? accentColor : "transparent",
              padding: isCurrent ? "4px 14px" : "4px 4px",
              borderRadius: 12,
              textShadow: isCurrent ? "none" : "0 6px 18px rgba(0,0,0,0.95), 0 0 4px #000",
              lineHeight: 1.15,
            }}
          >
            {word}
          </span>
        );
      })}
    </div>
  );
};

export const TikTokComposition: React.FC<TikTokVideoProps> = ({
  templateId,
  hookText,
  scenes,
  subtitles,
  audioUrl,
  showSafeZones = false,
}) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const accentColor = TEMPLATE_ACCENT[templateId] || "#FDE047";

  const hookScale = spring({ frame, fps, config: { damping: 11, stiffness: 180 } });
  const hookOpacity = interpolate(frame, [0, 6, fps * 2.5, fps * 3.0], [0, 1, 1, 0], {
    extrapolateRight: "clamp",
  });
  const progressPct = Math.min(100, (frame / Math.max(1, durationInFrames)) * 100);

  let cursorFrame = 0;

  return (
    <AbsoluteFill style={{ backgroundColor: "#000000" }}>
      {scenes.map((scene) => {
        const durationFrames = Math.max(1, Math.round(scene.durationSec * fps));
        const from = cursorFrame;
        cursorFrame += durationFrames;
        return (
          <Sequence key={scene.sceneId} from={from} durationInFrames={durationFrames}>
            <SceneLayer scene={scene} />
          </Sequence>
        );
      })}

      {/* Живой заголовок-хук без тяжёлой коробки */}
      <div
        style={{
          position: "absolute",
          top: 250,
          left: 64,
          right: 150,
          opacity: hookOpacity,
          transform: `scale(${0.85 + 0.15 * hookScale})`,
          fontFamily: "Liberation Sans, DejaVu Sans, sans-serif",
          fontSize: 66,
          fontWeight: 900,
          textAlign: "center",
          textTransform: "uppercase",
          color: accentColor,
          textShadow: "0 8px 24px rgba(0,0,0,0.98), 0 2px 6px rgba(0,0,0,1)",
          lineHeight: 1.1,
        }}
      >
        {hookText}
      </div>

      <DynamicCaptions subtitles={subtitles} accentColor={accentColor} />

      {/* Тонкий прогресс-бар удержания вверху */}
      <div
        style={{
          position: "absolute",
          top: 90,
          left: 48,
          right: 48,
          height: 8,
          borderRadius: 999,
          backgroundColor: "rgba(255,255,255,0.22)",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            width: `${progressPct}%`,
            height: "100%",
            backgroundColor: accentColor,
          }}
        />
      </div>

      {audioUrl ? <Audio src={audioUrl} /> : null}

      {showSafeZones && (
        <AbsoluteFill
          style={{
            borderTop: "220px solid rgba(255,0,0,0.22)",
            borderBottom: "380px solid rgba(255,0,0,0.22)",
            borderRight: "150px solid rgba(255,0,0,0.18)",
            pointerEvents: "none",
          }}
        />
      )}
    </AbsoluteFill>
  );
};