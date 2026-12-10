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
        model: str = "claude-haiku-4-5",
    ) -> TikTokScriptPayload:
        system_prompt = (
            "TikTok scriptwriter. Output ONLY compact valid JSON (no markdown, no unescaped double quotes). "
            "Girls=fictional adults 21+. Animals=safe, zero harm. Keep image_prompt clean/wholesome."
        )
        base_prompt = (
            f'Topic: "{topic}". Niche: "{niche}". Character: {character_name} ({character_prompt}).\n'
            'JSON schema: {"niche":"' + niche + '","format":"CuteFunnyMoment","title":"...","hook":"4-7 word hook",'
            '"alt_hooks":["h1","h2"],"duration_seconds":16,"scenes":[{"scene_id":"scene_1","start_time":0,"end_time":4,'
            '"camera_movement":"zoom_in","action":"short action","image_prompt":"vertical 9:16 cozy photo of '
            + character_name + '","spoken_line":"punchy 1-sentence line"}],"voiceover":"all spoken_lines combined",'
            '"caption":"short caption","hashtags":["#fyp","#viral"],"ai_disclosure_required":true}\n'
            'Return 4 scenes (~16s total). camera_movement in [zoom_in,zoom_out,pan_left,pan_right].'
        )
        models_to_try = [model, "deepseek-v4.1-flash-1017"]
        last_error: Exception | None = None

        for attempt, active_model in enumerate(models_to_try, start=1):
            resp = await self._router.run_text(
                TextGenerationRequest(
                    prompt=base_prompt,
                    system_prompt=system_prompt,
                    model=active_model,
                    max_tokens=1100,
                    temperature=0.35 if attempt == 1 else 0.15,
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
                print(f"  [script retry {attempt}/2 via {active_model}] parse error: {err}")

        raise last_error or RuntimeError("Failed to generate valid script JSON.")