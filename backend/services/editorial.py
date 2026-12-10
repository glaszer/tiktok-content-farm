import hashlib
import json
import re
from typing import Any, Literal
from pydantic import BaseModel, Field, ValidationError, model_validator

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


def _normalize_camera(raw: str) -> Literal["zoom_in", "zoom_out", "pan_left", "pan_right"]:
    val = str(raw or "").lower()
    if "out" in val:
        return "zoom_out"
    if "left" in val:
        return "pan_left"
    if "right" in val:
        return "pan_right"
    return "zoom_in"


class SceneSpec(BaseModel):
    scene_id: str
    start_time: float = 0.0
    end_time: float = 4.0
    visual_description: str = ""
    character_reference: str = ""
    camera_movement: Literal["zoom_in", "zoom_out", "pan_left", "pan_right"] = "zoom_in"
    action: str = ""
    lighting: str = "natural soft light"
    environment: str = "cozy interior"
    image_prompt: str
    video_prompt: str = "subtle camera motion"
    audio_instructions: str = "soft ambient sound"
    transition: str = "cut"
    spoken_line: str = ""

    @model_validator(mode="before")
    @classmethod
    def coerce_scene_fields(cls, raw: Any) -> Any:
        if not isinstance(raw, dict):
            return raw
        data = dict(raw)
        if "scene_id" not in data:
            num = data.get("scene_number", 1)
            data["scene_id"] = f"scene_{num}"
        data["camera_movement"] = _normalize_camera(data.get("camera_movement", "zoom_in"))
        if not data.get("spoken_line"):
            data["spoken_line"] = data.get("narration") or data.get("dialogue") or data.get("visual_description") or ""
        if not data.get("image_prompt"):
            data["image_prompt"] = data.get("visual_description") or data.get("action") or "cozy vertical portrait photo"
        return data


class TikTokScriptPayload(BaseModel):
    idea_id: str = ""
    niche: Literal["girls", "animals"]
    format: Literal[
        "CinematicStory",
        "FastHookReveal",
        "CuteFunnyMoment",
        "PovStory",
        "TransformationBeforeAfter",
    ] = "CuteFunnyMoment"
    title: str
    hook: str
    alt_hooks: list[str] = Field(default_factory=lambda: ["Wait for the end", "You will not expect this"])
    duration_seconds: int = Field(default=16, ge=8, le=60)
    scenes: list[SceneSpec] = Field(min_length=3, max_length=8)
    voiceover: str = ""
    caption: str = ""
    hashtags: list[str] = Field(default_factory=lambda: ["#fyp", "#viral"])
    ai_disclosure_required: bool = True

    @model_validator(mode="before")
    @classmethod
    def coerce_top_fields(cls, raw: Any) -> Any:
        if not isinstance(raw, dict):
            return raw
        data = dict(raw)
        allowed_formats = {
            "CinematicStory",
            "FastHookReveal",
            "CuteFunnyMoment",
            "PovStory",
            "TransformationBeforeAfter",
        }
        if data.get("format") not in allowed_formats:
            data["format"] = "CuteFunnyMoment"
        if not data.get("alt_hooks") or len(data["alt_hooks"]) < 2:
            hook = str(data.get("hook") or data.get("title") or "Look at this")
            data["alt_hooks"] = [f"POV: {hook}", "Wait until the final second"]
        if not data.get("voiceover") and isinstance(data.get("scenes"), list):
            lines = [str(s.get("spoken_line") or s.get("narration") or "").strip() for s in data["scenes"] if isinstance(s, dict)]
            data["voiceover"] = " ".join(part for part in lines if part) or str(data.get("hook") or data.get("title") or "Watch this.")
        return data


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
    return json.loads(cleaned, strict=False)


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
            "You are a viral short-form TikTok director. Output ONLY valid single-line-escaped JSON matching the exact schema. "
            "Never put raw newlines or unescaped double quotes inside JSON string values. "
            "Girls characters must strictly be fictional adults (21+). Animals must be safe, zero harm. "
            "In image_prompt, describe clean, wholesome, safe photographic scenes (avoid words like weapon, attack, laser beam, explosion, alien invasion, horror, scream, blood). "
            "Write punchy, high-retention 15-20s vertical scripts with 4 distinct visual scenes."
        )
        base_prompt = f"""
Create a TikTok video script in English for niche="{niche}" about topic: "{topic}".
Main recurring character: {character_name} ({character_prompt}).

Return ONLY raw valid JSON with these EXACT keys:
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
        models_to_try = [model, "gpt-6.2-sol", "claude-haiku-4-5"]
        last_error: Exception | None = None

        for attempt, active_model in enumerate(models_to_try, start=1):
            extra_hint = ""
            if last_error is not None:
                extra_hint = f"PREVIOUS ATTEMPT FAILED ({last_error}). Strictly follow the exact JSON keys below and output ONLY JSON.\n\n"

            resp = await self._router.run_text(
                TextGenerationRequest(
                    prompt=extra_hint + base_prompt,
                    system_prompt=system_prompt,
                    model=active_model,
                    max_tokens=2600,
                    temperature=0.35 if attempt == 1 else 0.2,
                ),
                scope=niche,
            )
            try:
                parsed = _extract_json_object(resp.text)
                if "niche" not in parsed:
                    parsed["niche"] = niche
                return TikTokScriptPayload.model_validate(parsed)
            except (json.JSONDecodeError, ValidationError) as err:
                last_error = err
                print(f"  [script retry {attempt}/3 via {active_model}] parse error: {err}")

        raise last_error or RuntimeError("Failed to generate valid script JSON.")