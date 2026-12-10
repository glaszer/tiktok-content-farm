import React from "react";
import { Composition } from "remotion";
import { TikTokComposition } from "./TikTokComposition";
import { FableCustomScene, type FableProps } from "./FableCustomScene";
import type { TikTokVideoProps } from "./types";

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

const DEFAULT_FABLE_PROPS: FableProps = {
  hookText: "Fable 5.2 Motion Graphics",
  durationSec: 12,
  subtitles: [],
};

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="TikTokVertical9x16"
        component={TikTokComposition}
        width={1080}
        height={1920}
        fps={30}
        durationInFrames={300}
        defaultProps={DEFAULT_PROPS}
        calculateMetadata={({ props }) => {
          const totalSec = props.scenes.reduce((acc, s) => acc + s.durationSec, 0);
          return {
            durationInFrames: Math.max(30, Math.round(totalSec * 30)),
          };
        }}
      />
      <Composition
        id="FableCustom9x16"
        component={FableCustomScene}
        width={1080}
        height={1920}
        fps={30}
        durationInFrames={360}
        defaultProps={DEFAULT_FABLE_PROPS}
        calculateMetadata={({ props }) => {
          return {
            durationInFrames: Math.max(60, Math.round((props.durationSec || 12) * 30)),
          };
        }}
      />
    </>
  );
};