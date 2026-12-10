export type TemplateId =
  | "CinematicStory"
  | "FastHookReveal"
  | "CuteFunnyMoment"
  | "PovStory"
  | "TransformationBeforeAfter";

export interface SceneAssetInput {
  sceneId: string;
  imageUrl: string;
  videoUrl?: string;
  durationSec: number;
  motionPreset: "zoom_in" | "zoom_out" | "pan_left" | "pan_right";
  captionLine?: string;
}

export interface SubtitleWord {
  text: string;
  startSec: number;
  endSec: number;
}

export interface TikTokVideoProps {
  templateId: TemplateId;
  hookText: string;
  niche: "girls" | "animals";
  scenes: SceneAssetInput[];
  subtitles: SubtitleWord[];
  audioUrl?: string;
  showSafeZones?: boolean;
}