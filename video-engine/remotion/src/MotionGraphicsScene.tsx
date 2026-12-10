import React from "react";
import {
  AbsoluteFill,
  Audio,
  Sequence,
  interpolate,
  random,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import type { MotionGraphicsProps, MotionSceneItem, SubtitleWord } from "./types";

const SceneIcon: React.FC<{ tag: MotionSceneItem["visualTag"]; color: string; frame: number }> = ({
  tag,
  color,
  frame,
}) => {
  const pulse = 1 + 0.06 * Math.sin(frame * 0.14);
  const rotate = Math.sin(frame * 0.08) * 6;

  return (
    <svg
      width="260"
      height="260"
      viewBox="0 0 200 200"
      style={{ transform: `scale(${pulse}) rotate(${rotate}deg)` }}
    >
      <defs>
        <radialGradient id="orbGlow" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor={color} stopOpacity="0.9" />
          <stop offset="100%" stopColor={color} stopOpacity="0" />
        </radialGradient>
      </defs>
      <circle cx="100" cy="100" r="92" fill="url(#orbGlow)" opacity="0.35" />
      <circle cx="100" cy="100" r="68" fill="#18181B" stroke={color} strokeWidth="5" />
      {tag === "mystery" && (
        <>
          <circle cx="78" cy="92" r="10" fill={color} />
          <circle cx="122" cy="92" r="10" fill={color} />
          <path d="M78 126 Q100 116 122 126" stroke="#FFF" strokeWidth="6" fill="none" strokeLinecap="round" />
        </>
      )}
      {tag === "shock" && (
        <>
          <circle cx="76" cy="86" r="12" fill="#FFF" />
          <circle cx="124" cy="86" r="12" fill="#FFF" />
          <circle cx="76" cy="86" r="5" fill="#09090B" />
          <circle cx="124" cy="86" r="5" fill="#09090B" />
          <ellipse cx="100" cy="126" rx="14" ry="18" fill={color} />
        </>
      )}
      {tag !== "mystery" && tag !== "shock" && (
        <>
          <path d="M68 88 Q78 76 88 88" stroke={color} strokeWidth="6" fill="none" strokeLinecap="round" />
          <path d="M112 88 Q122 76 132 88" stroke={color} strokeWidth="6" fill="none" strokeLinecap="round" />
          <path d="M74 118 Q100 142 126 118" stroke="#FFF" strokeWidth="6" fill="none" strokeLinecap="round" />
        </>
      )}
    </svg>
  );
};

const AnimatedCard: React.FC<{ item: MotionSceneItem; index: number; total: number }> = ({
  item,
  index,
  total,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const enter = spring({ frame, fps, config: { damping: 12, stiffness: 170 } });
  const slideY = interpolate(enter, [0, 1], [120, 0]);
  const accent = item.accentHex || "#38BDF8";

  return (
    <AbsoluteFill
      style={{
        justifyContent: "center",
        alignItems: "center",
        paddingBottom: 220,
      }}
    >
      <div
        style={{
          width: 840,
          borderRadius: 40,
          background: "rgba(24, 24, 27, 0.82)",
          border: `3px solid ${accent}`,
          boxShadow: `0 24px 80px ${accent}44`,
          padding: "56px 48px",
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          gap: 28,
          transform: `translateY(${slideY}px) scale(${0.9 + 0.1 * enter})`,
        }}
      >
        <div
          style={{
            fontSize: 28,
            fontWeight: 800,
            letterSpacing: 3,
            color: accent,
            textTransform: "uppercase",
            fontFamily: "Liberation Sans, DejaVu Sans, sans-serif",
          }}
        >
          PART {index + 1} / {total}
        </div>
        <SceneIcon tag={item.visualTag} color={accent} frame={frame} />
        <div
          style={{
            fontSize: 52,
            fontWeight: 900,
            color: "#FFFFFF",
            textAlign: "center",
            lineHeight: 1.15,
            fontFamily: "Liberation Sans, DejaVu Sans, sans-serif",
          }}
        >
          {item.headline}
        </div>
        {/* Живой аудио-визуализатор */}
        <div style={{ display: "flex", alignItems: "flex-end", gap: 10, height: 48 }}>
          {Array.from({ length: 14 }).map((_, i) => {
            const h = 14 + Math.abs(Math.sin(frame * 0.28 + i * 0.7)) * 34;
            return (
              <div
                key={i}
                style={{
                  width: 12,
                  height: h,
                  borderRadius: 99,
                  backgroundColor: accent,
                }}
              />
            );
          })}
        </div>
      </div>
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
  const span = Math.max(0.2, active.endSec - active.startSec);
  const idxActive = Math.floor(Math.min(0.999, Math.max(0, (currentSec - active.startSec) / span)) * words.length);

  return (
    <div
      style={{
        position: "absolute",
        bottom: 410,
        left: 64,
        right: 160,
        display: "flex",
        flexWrap: "wrap",
        justifyContent: "center",
        gap: "12px 16px",
      }}
    >
      {words.map((w, i) => {
        const current = i === idxActive;
        return (
          <span
            key={`${i}-${w}`}
            style={{
              fontFamily: "Liberation Sans, DejaVu Sans, sans-serif",
              fontSize: current ? 70 : 62,
              fontWeight: 900,
              textTransform: "uppercase",
              color: current ? "#09090B" : "#FFFFFF",
              backgroundColor: current ? accentColor : "transparent",
              padding: current ? "4px 14px" : "4px 4px",
              borderRadius: 12,
              textShadow: current ? "none" : "0 6px 16px rgba(0,0,0,0.95)",
            }}
          >
            {w}
          </span>
        );
      })}
    </div>
  );
};

export const MotionGraphicsScene: React.FC<MotionGraphicsProps> = ({
  hookText,
  scenes,
  subtitles,
  audioUrl,
}) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const hueShift = interpolate(frame, [0, Math.max(1, durationInFrames)], [215, 285]);
  const primaryAccent = scenes[0]?.accentHex || "#FDE047";
  const progressPct = Math.min(100, (frame / Math.max(1, durationInFrames)) * 100);
  const hookScale = spring({ frame, fps, config: { damping: 11, stiffness: 190 } });
  const hookOpacity = interpolate(frame, [0, 6, fps * 2.4, fps * 2.9], [0, 1, 1, 0], {
    extrapolateRight: "clamp",
  });

  let cursor = 0;

  return (
    <AbsoluteFill
      style={{
        background: `radial-gradient(circle at 25% 20%, hsl(${hueShift}, 72%, 24%) 0%, #09090B 68%)`,
        overflow: "hidden",
      }}
    >
      {/* Фоновые частицы */}
      {Array.from({ length: 18 }).map((_, i) => {
        const x = random(`x-${i}`) * 1080;
        const baseY = random(`y-${i}`) * 1920;
        const speed = 1.2 + random(`s-${i}`) * 2.5;
        const y = (baseY - frame * speed + 1920 * 5) % 1920;
        const size = 6 + random(`r-${i}`) * 14;
        return (
          <div
            key={i}
            style={{
              position: "absolute",
              left: x,
              top: y,
              width: size,
              height: size,
              borderRadius: "50%",
              backgroundColor: primaryAccent,
              opacity: 0.25,
            }}
          />
        );
      })}

      {scenes.map((scene, idx) => {
        const durFrames = Math.max(15, Math.round(scene.durationSec * fps));
        const from = cursor;
        cursor += durFrames;
        return (
          <Sequence key={scene.sceneId} from={from} durationInFrames={durFrames}>
            <AnimatedCard item={scene} index={idx} total={scenes.length} />
          </Sequence>
        );
      })}

      <div
        style={{
          position: "absolute",
          top: 210,
          left: 64,
          right: 150,
          opacity: hookOpacity,
          transform: `scale(${0.85 + 0.15 * hookScale})`,
          fontFamily: "Liberation Sans, DejaVu Sans, sans-serif",
          fontSize: 64,
          fontWeight: 900,
          textAlign: "center",
          textTransform: "uppercase",
          color: "#FDE047",
          textShadow: "0 8px 24px rgba(0,0,0,0.95)",
        }}
      >
        {hookText}
      </div>

      <DynamicCaptions subtitles={subtitles} accentColor={primaryAccent} />

      <div
        style={{
          position: "absolute",
          top: 90,
          left: 48,
          right: 48,
          height: 8,
          borderRadius: 999,
          backgroundColor: "rgba(255,255,255,0.2)",
        }}
      >
        <div style={{ width: `${progressPct}%`, height: "100%", backgroundColor: primaryAccent, borderRadius: 999 }} />
      </div>

      {audioUrl ? <Audio src={audioUrl} /> : null}
    </AbsoluteFill>
  );
};