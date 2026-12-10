export type TemplateId =
  | "CinematicStory"
  | "FastHookReveal"
  | "CuteFunnyMoment"
  | "PovStory"
  | "TransformationBeforeAfter";

export type SceneAssetInput = {
  sceneId: string;
  imageUrl: string;
  videoUrl?: string;
  durationSec: number;
  motionPreset: "zoom_in" | "zoom_out" | "pan_left" | "pan_right";
  captionLine?: string;
};

export type SubtitleWord = {
  text: string;
  startSec: number;
  endSec: number;
};

export type TikTokVideoProps = {
  templateId: TemplateId;
  hookText: string;
  niche: "girls" | "animals";
  scenes: SceneAssetInput[];
  subtitles: SubtitleWord[];
  audioUrl?: string;
  showSafeZones?: boolean;
};

export type MotionSceneItem = {
  sceneId: string;
  headline: string;
  visualTag: "curious" | "shock" | "cozy" | "mystery" | "laugh";
  accentHex: string;
  durationSec: number;
};

export type MotionGraphicsProps = {
  hookText: string;
  niche: "girls" | "animals";
  durationSec: number;
  scenes: MotionSceneItem[];
  subtitles: SubtitleWord[];
  audioUrl?: string;
};