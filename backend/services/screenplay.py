from dataclasses import dataclass
import json
import re
from typing import Any, Literal
from pydantic import BaseModel, Field

from providers.base import TextGenerationRequest
from providers.router import ModelRouter


CameraMoveType = Literal[
    "crash_zoom_dutch",
    "tracking_slider_pan",
    "suspense_slow_dolly",
    "reaction_shake_whip",
    "hero_settle_wide",
]


class ScreenplayBeat(BaseModel):
    beat_number: int = Field(ge=1, le=4)
    beat_role: Literal["hook", "setup", "twist_climax", "payoff"]
    duration_ratio: float = Field(ge=0.15, le=0.45)
    action_description: str
    spoken_line: str
    camera_move: CameraMoveType
    lighting_mood: Literal["dim_moonlight", "flicker_suspense", "warm_burst", "cozy_amber"]
    character_expression: Literal["curious_blink", "wide_pupil_shock", "sneaky_crouch", "smug_purr"]


class ScreenplayStructure(BaseModel):
    hook_text: str
    beats: list[ScreenplayBeat] = Field(min_length=4, max_length=4)
    full_voiceover: str
    sound_cues: list[str] = Field(default_factory=lambda: ["whoosh", "soft_thud", "chime"])


def extract_json(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if m:
        cleaned = m.group(1)
    else:
        s, e = cleaned.find("{"), cleaned.rfind("}")
        if s != -1 and e != -1:
            cleaned = cleaned[s : e + 1]
    cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
    return json.loads(cleaned, strict=False)


class ScreenplayEngine:
    """Implements agent-screenplay retention beats & cinecode shot grammar."""

    def __init__(self, router: ModelRouter) -> None:
        self._router = router

    async def generate_beat_screenplay(
        self,
        topic: str,
        niche: str,
        character_name: str,
        character_prompt: str,
        channel_handle: str,
    ) -> ScreenplayStructure:
        prompt = f"""You are an elite short-form video director following the viral 4-Beat Screenplay structure:
Beat 1 (0.0s-3.0s) [HOOK]: Instant visual anomaly + punchy curiosity hook (camera: crash_zoom_dutch).
Beat 2 (3.0s-6.5s) [SETUP]: Character investigates, tension builds (camera: tracking_slider_pan or suspense_slow_dolly).
Beat 3 (6.5s-10.5s) [TWIST/CLIMAX]: Unexpected turn of events, high energy (camera: reaction_shake_whip).
Beat 4 (10.5s-End) [PAYOFF]: Funny, satisfying, or wholesome resolution (camera: hero_settle_wide).

Topic: "{topic}"
Niche: {niche}
Hero: {character_name} ({character_prompt})
Channel: {channel_handle}

Return ONLY valid JSON (no markdown):
{{
  "hook_text": "3-6 WORDS HOOK IN CAPS",
  "beats": [
    {{
      "beat_number": 1,
      "beat_role": "hook",
      "duration_ratio": 0.25,
      "action_description": "Miso spots a tiny shadow twitching near the lamp",
      "spoken_line": "3 AM, and the hallway was not empty.",
      "camera_move": "crash_zoom_dutch",
      "lighting_mood": "dim_moonlight",
      "character_expression": "curious_blink"
    }},
    {{
      "beat_number": 2,
      "beat_role": "setup",
      "duration_ratio": 0.25,
      "action_description": "Slowly creeps forward with big dilated pupils",
      "spoken_line": "Target acquired: zero explanation required.",
      "camera_move": "suspense_slow_dolly",
      "lighting_mood": "flicker_suspense",
      "character_expression": "sneaky_crouch"
    }},
    {{
      "beat_number": 3,
      "beat_role": "twist_climax",
      "duration_ratio": 0.25,
      "action_description": "He pounces and attacks his own tail by accident",
      "spoken_line": "The intruder was attached to his own backside.",
      "camera_move": "reaction_shake_whip",
      "lighting_mood": "warm_burst",
      "character_expression": "wide_pupil_shock"
    }},
    {{
      "beat_number": 4,
      "beat_role": "payoff",
      "duration_ratio": 0.25,
      "action_description": "Grooms paw casually pretending it was all part of the master plan",
      "spoken_line": "Case closed. Dignity restored.",
      "camera_move": "hero_settle_wide",
      "lighting_mood": "cozy_amber",
      "character_expression": "smug_purr"
    }}
  ],
  "full_voiceover": "3 AM, and the hallway was not empty. Target acquired: zero explanation required. The intruder was attached to his own backside. Case closed. Dignity restored.",
  "sound_cues": ["whoosh", "impact", "chime"]
}}
"""
        resp = await self._router.run_text(
            TextGenerationRequest(
                prompt=prompt,
                system_prompt="Output ONLY valid single-line-escaped JSON adhering to the 4-Beat Screenplay schema.",
                model="claude-haiku-4-5",
                max_tokens=950,
                temperature=0.35,
            ),
            scope=niche,  # type: ignore[arg-type]
        )
        data = extract_json(resp.text)
        return ScreenplayStructure.model_validate(data)