import React from "react";
import { AbsoluteFill, Audio, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import type { SubtitleWord } from "./types";

export interface FableProps {
  hookText: string;
  durationSec: number;
  subtitles: SubtitleWord[];
  audioUrl?: string;
}

export const FableCustomScene: React.FC<FableProps> = ({ hookText, subtitles, audioUrl }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const currentSec = frame / fps;
  const pop = spring({ frame, fps, config: { damping: 12 } });
  const bgHue = interpolate(frame, [0, 300], [220, 290]);
  const active = subtitles.find((s) => currentSec >= s.startSec && currentSec <= s.endSec);

  return (
    <AbsoluteFill
      style={{
        background: `linear-gradient(160deg, hsl(${bgHue}, 75%, 18%) 0%, #09090B 100%)`,
        justifyContent: "center",
        alignItems: "center",
        fontFamily: "Liberation Sans, DejaVu Sans, sans-serif",
      }}
    >
      <div
        style={{
          color: "#FDE047",
          fontSize: 68,
          fontWeight: 900,
          textAlign: "center",
          padding: "0 80px",
          transform: `scale(${pop})`,
        }}
      >
        {hookText}
      </div>
      {active && (
        <div
          style={{
            position: "absolute",
            bottom: 420,
            left: 72,
            right: 160,
            textAlign: "center",
            color: "#FFFFFF",
            fontSize: 62,
            fontWeight: 800,
          }}
        >
          {active.text}
        </div>
      )}
      {audioUrl ? <Audio src={audioUrl} /> : null}
    </AbsoluteFill>
  );
};