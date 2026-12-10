import React from "react";
import { Composition } from "remotion";
import { TikTokComposition } from "./TikTokComposition";
import { MotionGraphicsScene } from "./MotionGraphicsScene";
import { FableCustomScene, type FableProps } from "./FableCustomScene";
import type { MotionGraphicsProps, TikTokVideoProps } from "./types";

const DEFAULT_PROPS: TikTokVideoProps = {
  templateId: "CinematicStory",
  hookText: "Default TikTok Hook",
  niche: "animals",
  scenes: [
    {
      sceneId: "scene-1",
      imageUrl: "https://via.placeholder.com/1080x1920",
      durationSec: 5,
      motionPreset: "zoom_in",
    },
  ],
  subtitles: [],
  showSafeZones: false,
};

const DEFAULT_MOTION_PROPS: MotionGraphicsProps = {
  hookText: "Motion Graphics Studio",
  niche: "animals",
  durationSec: 12,
  scenes: [
    { sceneId: "s1", headline: "Loading Scene", visualTag: "curious", accentHex: "#FDE047", durationSec: 12 },
  ],
  subtitles: [],
};

const DEFAULT_FABLE_PROPS: FableProps = {
  hookText: "Fable Motion",
  durationSec: 12,
  subtitles: [],
};

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="TikTokVertical9x16"
        component={TikTokComposition as unknown as React.ComponentType<Record<string, unknown>>}
        width={1080}
        height={1920}
        fps={30}
        durationInFrames={300}
        defaultProps={DEFAULT_PROPS}
        calculateMetadata={({ props }) => {
          const typed = props as unknown as TikTokVideoProps;
          const totalSec = (typed.scenes || []).reduce((acc, s) => acc + s.durationSec, 0);
          return {
            durationInFrames: Math.max(30, Math.round(totalSec * 30)),
          };
        }}
      />
      <Composition
        id="MotionGraphics9x16"
        component={MotionGraphicsScene as unknown as React.ComponentType<Record<string, unknown>>}
        width={1080}
        height={1920}
        fps={30}
        durationInFrames={360}
        defaultProps={DEFAULT_MOTION_PROPS}
        calculateMetadata={({ props }) => {
          const typed = props as unknown as MotionGraphicsProps;
          return {
            durationInFrames: Math.max(60, Math.round((typed.durationSec || 12) * 30)),
          };
        }}
      />
      <Composition
        id="FableCustom9x16"
        component={FableCustomScene as unknown as React.ComponentType<Record<string, unknown>>}
        width={1080}
        height={1920}
        fps={30}
        durationInFrames={360}
        defaultProps={DEFAULT_FABLE_PROPS}
        calculateMetadata={({ props }) => {
          const typed = props as unknown as FableProps;
          return {
            durationInFrames: Math.max(60, Math.round((typed.durationSec || 12) * 30)),
          };
        }}
      />
    </>
  );
};