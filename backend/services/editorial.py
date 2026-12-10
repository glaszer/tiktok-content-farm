import hashlib
import json
import re
from typing import Literal
from pydantic import BaseModel, Field, ValidationError

from providers.base import TextGenerationRequest
from providers.router import ModelRouter


SCORE_WEIGHTS = {
    "hook_potential": 20,
    "emotional_appeal": 15,
    "originality": 15,
    "watch_potential": 15,
    "replay_potential": 10,
    "share_potential": 10,
    "story_clarity": 10,
    "production_cost": 5,
}


class ScoreBreakdown(BaseModel):
    hook_potential: float = Field(ge=0, le=20)
    emotional_appeal: float = Field(ge=0, le=15)
    originality: float = Field(ge=0, le=15)
    watch_potential: float = Field(ge=0, le=15)
    replay_potential: float = Field(ge=0, le=10)
    share_potential: float = Field(ge=0, le=10)
    story_clarity: float = Field(ge=0, le=10)
    production_cost: float = Field(ge=0, le=5)

    @property
    def total(self) -> float:
        return round(
            self.hook_potential
            + self.emotional_appeal
            + self.originality
            + self.watch_potential
            + self.replay_potential
            + self.share_potential
            + self.story_clarity
            + self.production_cost,
            2,
        )


def classify_idea_score(total: float) -> Literal["rejected", "experimental", "priority"]:
    if total < 65:
        return "rejected"
    if total < 80:
        return "experimental"
    return "priority"


def compute_dedup_hash(niche: str, title: str, concept: str) -> str:
    normalized = re.sub(r"\s+", " ", f"{niche}:{title}:{concept}".strip().lower())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class SceneSpec(BaseModel):
    scene_id: str
    start_time: float
    end_time: float
    visual_description: str
    character_reference: str
    camera_movement: Literal["zoom_in", "zoom_out", "pan_left", "pan_right"]
    action: str
    lighting: str
    environment: str
    image_prompt: str
    video_prompt: str
    audio_instructions: str
    transition: str
    spoken_line: str


class TikTokScriptPayload(BaseModel):
    idea_id: str = ""
    niche: Literal["girls", "animals"]
    format: Literal[
        "CinematicStory",
        "FastHookReveal",
        "CuteFunnyMoment",
        "PovStory",
        "TransformationBeforeAfter",
    ]
    title: str
    hook: str
    alt_hooks: list[str] = Field(min_length=2, max_length=3)
    duration_seconds: int = Field(ge=10, le=45)
    scenes: list[SceneSpec] = Field(min_length=3, max_length=8)
    voiceover: str
    caption: str
    hashtags: list[str]
    ai_disclosure_required: bool = True


def _extract_json_object(raw_text: str) -> dict:
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        brace_start = cleaned.find("{")
        brace_end = cleaned.rfind("}")
        if brace_start != -1 and brace_end != -1:
            cleaned = cleaned[brace_start : brace_end + 1]

    cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
    return json.loads(cleaned)


class EditorialEngine:
    def __init__(self, router: ModelRouter) -> None:
        self._router = router

    async def generate_script(
        self,
        niche: Literal["girls", "animals"],
        character_name: str,
        character_prompt: str,
        topic: str,
        model: str = "claude-sonnet-5",
    ) -> TikTokScriptPayload:
        system_prompt = (
            "You are a viral short-form TikTok director. Output ONLY valid RFC 8259 JSON matching the exact schema. "
            "Never put unescaped double quotes inside JSON string values (use apostrophes instead). "
            "Girls characters must strictly be fictional adults (21+). Animals must be safe, zero harm. "
            "In image_prompt, describe clean, wholesome, safe photographic scenes (avoid words like weapon, attack, laser beam, explosion, alien invasion, horror, scream, blood). "
            "Write punchy, high-retention 15-20s vertical scripts with 4 distinct visual scenes."
        )
        base_prompt = f"""
Create a TikTok video script in English for niche='{niche}' about topic: "{topic}".
Main recurring character: {character_name} ({character_prompt}).

Return ONLY raw valid JSON (no markdown, no comments, no unescaped quotes inside values):
{{
  "niche": "{niche}",
  "format": "CuteFunnyMoment",
  "title": "short title",
  "hook": "3-word to 8-word scroll-stopping hook",
  "alt_hooks": ["alt hook 1", "alt hook 2"],
  "duration_seconds": 16,
  "scenes": [
    {{
      "scene_id": "scene_1",
      "start_time": 0,
      "end_time": 4,
      "visual_description": "description",
      "character_reference": "{character_name}",
      "camera_movement": "zoom_in",
      "action": "what happens",
      "lighting": "warm evening light",
      "environment": "cozy room",
      "image_prompt": "detailed vertical 9:16 cozy cinematic photo keeping {character_name} exact look",
      "video_prompt": "motion description",
      "audio_instructions": "soft chime",
      "transition": "cut",
      "spoken_line": "Short sentence spoken in this scene."
    }}
  ],
  "voiceover": "Full combined narration text across all scenes.",
  "caption": "TikTok caption text",
  "hashtags": ["#cat", "#storytime", "#fyp"],
  "ai_disclosure_required": true
}}
Provide 4 scenes totaling ~16 seconds. camera_movement must be one of: zoom_in, zoom_out, pan_left, pan_right.
"""
        prompt_to_send = base_prompt
        last_error: Exception | None = None

        for attempt in range(1, 4):
            resp = await self._router.run_text(
                TextGenerationRequest(
                    prompt=prompt_to_send,
                    system_prompt=system_prompt,
                    model=model if attempt < 3 else "claude-haiku-4-5",
                    max_tokens=2400,
                    temperature=0.4 if attempt == 1 else 0.15,
                ),
                scope=niche,
            )
            try:
                parsed = _extract_json_object(resp.text)
                return TikTokScriptPayload.model_validate(parsed)
            except (json.JSONDecodeError, ValidationError) as err:
                last_error = err
                print(f"  [script retry {attempt}/3] JSON/schema parse error: {err}")
                prompt_to_send = (
                    f"Your previous output had a JSON/schema error: {err}.\n"
                    f"Fix all syntax/escaping issues and return ONLY valid JSON for the same request:\n{resp.text[:3500]}"
                )

        raise last_error or RuntimeError("Failed to generate valid script JSON.")