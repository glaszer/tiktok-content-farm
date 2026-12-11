import React from "react";
import { Composition } from "remotion";
import { StoryVideo } from "./StoryVideo";
import type { StoryProps } from "./types";

// Заглушка без внешних URL: рендер всегда получает реальные props из produce_story.py.
const DEFAULT_PROPS: StoryProps = {
  hookText: "STORY",
  handle: "@channel",
  accentHex: "#FDE047",
  mood: "warm",
  niche: "animals",
  durationSec: 4,
  scenes: [],
  words: [],
};

export const RemotionRoot: React.FC = () => (
  <Composition
    id="StoryVideo9x16"
    component={StoryVideo as unknown as React.ComponentType<Record<string, unknown>>}
    width={1080}
    height={1920}
    fps={30}
    durationInFrames={120}
    defaultProps={DEFAULT_PROPS as unknown as Record<string, unknown>}
    calculateMetadata={({ props }) => {
      const typed = props as unknown as StoryProps;
      return { durationInFrames: Math.max(30, Math.round((typed.durationSec || 4) * 30)) };
    }}
  />
);
