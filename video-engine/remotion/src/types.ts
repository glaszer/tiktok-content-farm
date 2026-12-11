export type Mood = "tense" | "warm" | "playful" | "dreamy" | "comic";
export type Motion = "zoom_in" | "zoom_out" | "pan_left" | "pan_right";

export type SceneAssetInput = {
  sceneId: string;
  imageUrl: string;
  durationSec: number;
  motionPreset: Motion;
};

export type SubtitleWord = {
  text: string;
  startSec: number;
  endSec: number;
};

export type StoryProps = {
  hookText: string;
  handle: string;
  accentHex: string;
  mood: Mood;
  niche: "girls" | "animals";
  durationSec: number;
  scenes: SceneAssetInput[];
  words: SubtitleWord[];
  audioUrl?: string;
  timing?: {
    fps: number;
    totalFrames: number;
    beats: { role: string; startFrame: number; endFrame: number; motion: Motion }[];
  };
};
