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
  CuteFunnyMoment: "#F472B6",
  PovStory: "#38BDF8",
  TransformationBeforeAfter: "#10B981",
};

const SceneLayer: React.FC<{ scene: SceneAssetInput; accentColor: string; templateId: TemplateId }> = ({
  scene,
  accentColor,
  templateId,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const totalFrames = Math.max(1, Math.round(scene.durationSec * fps));

  const scale =
    scene.motionPreset === "zoom_out"
      ? interpolate(frame, [0, totalFrames], [1.14, 1.0], { extrapolateRight: "clamp" })
      : interpolate(frame, [0, totalFrames], [1.0, 1.14], { extrapolateRight: "clamp" });

  const translateX =
    scene.motionPreset === "pan_left"
      ? interpolate(frame, [0, totalFrames], [28, -28], { extrapolateRight: "clamp" })
      : scene.motionPreset === "pan_right"
      ? interpolate(frame, [0, totalFrames], [-28, 28], { extrapolateRight: "clamp" })
      : 0;

  const badgeSpring = spring({ frame, fps, config: { damping: 14 } });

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
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
          />
        )}
      </AbsoluteFill>

      {/* Градиент под TikTok safe-zone для читаемости текста */}
      <AbsoluteFill
        style={{
          background:
            "linear-gradient(180deg, rgba(0,0,0,0.55) 0%, rgba(0,0,0,0.0) 28%, rgba(0,0,0,0.0) 62%, rgba(0,0,0,0.75) 100%)",
        }}
      />

      {templateId === "TransformationBeforeAfter" && scene.captionLine && (
        <div
          style={{
            position: "absolute",
            top: 200,
            left: 64,
            padding: "10px 24px",
            borderRadius: 999,
            backgroundColor: accentColor,
            color: "#09090B",
            fontSize: 34,
            fontWeight: 800,
            fontFamily: "Liberation Sans, DejaVu Sans, sans-serif",
            transform: `scale(${badgeSpring})`,
          }}
        >
          {scene.captionLine}
        </div>
      )}
    </AbsoluteFill>
  );
};

const SubtitleOverlay: React.FC<{ subtitles: SubtitleWord[]; accentColor: string }> = ({
  subtitles,
  accentColor,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const currentSec = frame / fps;

  const activeWord = subtitles.find(
    (item) => currentSec >= item.startSec && currentSec <= item.endSec
  );
  if (!activeWord) {
    return null;
  }

  return (
    <div
      style={{
        position: "absolute",
        bottom: 430, // Выше зоны описания/кнопок TikTok
        left: 72,
        right: 170, // Отступ от правого столбца иконок лайка/комментов
        textAlign: "center",
        fontFamily: "Liberation Sans, DejaVu Sans, sans-serif",
        fontSize: 64,
        fontWeight: 900,
        lineHeight: 1.12,
        color: "#FFFFFF",
        textShadow: `0 6px 20px rgba(0,0,0,0.9), 0 0 8px ${accentColor}`,
      }}
    >
      {activeWord.text}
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
  const { fps } = useVideoConfig();
  const accentColor = TEMPLATE_ACCENT[templateId];

  const hookOpacity = interpolate(frame, [0, 8, fps * 2.5, fps * 3.0], [0, 1, 1, 0], {
    extrapolateRight: "clamp",
  });

  let cursorFrame = 0;

  return (
    <AbsoluteFill style={{ backgroundColor: "#000000" }}>
      {scenes.map((scene) => {
        const durationFrames = Math.max(1, Math.round(scene.durationSec * fps));
        const from = cursorFrame;
        cursorFrame += durationFrames;
        return (
          <Sequence key={scene.sceneId} from={from} durationInFrames={durationFrames}>
            <SceneLayer scene={scene} accentColor={accentColor} templateId={templateId} />
          </Sequence>
        );
      })}

      {/* Хук в первые 3 секунды в безопасной верхней зоне */}
      <div
        style={{
          position: "absolute",
          top: 295,
          left: 72,
          right: 170,
          opacity: hookOpacity,
          fontFamily: "Liberation Sans, DejaVu Sans, sans-serif",
          fontSize: 54,
          fontWeight: 900,
          color: "#FFFFFF",
          backgroundColor: "rgba(9,9,11,0.72)",
          borderLeft: `10px solid ${accentColor}`,
          padding: "18px 26px",
          borderRadius: 16,
        }}
      >
        {hookText}
      </div>

      <SubtitleOverlay subtitles={subtitles} accentColor={accentColor} />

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