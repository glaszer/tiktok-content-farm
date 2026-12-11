from dataclasses import dataclass
import json
import random
import re
from typing import Any, Literal
from pydantic import BaseModel, Field

from backend.services.editorial import ScoreBreakdown, classify_idea_score, compute_dedup_hash
from providers.base import TextGenerationRequest
from providers.router import ModelRouter


MoodKey = Literal[
    "late_night_mystery",
    "chaotic_comedy",
    "cozy_slice_of_life",
    "heartwarming_twist",
    "cinematic_reveal",
]

MOOD_VISUAL_PRESETS: dict[MoodKey, dict[str, Any]] = {
    "late_night_mystery": {
        "lighting_rig": "Cool moonlight rim light with a warm practical lamp contrast and volumetric fog",
        "camera_rig": "Slow creeping dolly push into medium close-up, subtle low-angle Dutch tilt, then wide reveal",
        "camera_sequence": ["zoom_in", "pan_left", "zoom_in", "zoom_out"],
        "particles": "floating dust motes and faint fireflies",
        "pacing": "deliberate suspenseful cuts (3.5s-4.5s)",
        "preferred_skill": "low-poly",
    },
    "chaotic_comedy": {
        "lighting_rig": "Bright punchy studio key light with crisp saturated edge highlights",
        "camera_rig": "Snappy whip-pans, rapid zoom-ins on reactions, sudden wide crash-out shot",
        "camera_sequence": ["zoom_in", "pan_right", "pan_left", "zoom_out"],
        "particles": "energetic sparkle bursts",
        "pacing": "fast comedic cuts (2.0s-3.0s)",
        "preferred_skill": "minecraft",
    },
    "cozy_slice_of_life": {
        "lighting_rig": "Golden-hour warm amber glow with soft bounced shadows",
        "camera_rig": "Gentle handheld breathing drift and slow lateral slider pan",
        "camera_sequence": ["pan_left", "zoom_in", "pan_right", "zoom_out"],
        "particles": "warm sunlit dust particles",
        "pacing": "relaxed storytelling rhythm (3.5s)",
        "preferred_skill": "low-poly",
    },
    "heartwarming_twist": {
        "lighting_rig": "Soft dusk gradient shifting into radiant warm golden illumination on finale",
        "camera_rig": "Orbiting arc shot moving from distant framing to intimate close-up",
        "camera_sequence": ["zoom_out", "pan_right", "zoom_in", "zoom_in"],
        "particles": "soft rising warm embers",
        "pacing": "building emotional crescendo (3.0s-4.0s)",
        "preferred_skill": "kurzgesagt",
    },
    "cinematic_reveal": {
        "lighting_rig": "High-contrast dramatic spotlight with deep shadows and rim glow",
        "camera_rig": "Top-down establishing sweep dropping into low-angle hero push-in",
        "camera_sequence": ["zoom_out", "zoom_in", "pan_left", "zoom_in"],
        "particles": "subtle atmospheric snow or mist",
        "pacing": "cinematic dramatic pauses (3.5s)",
        "preferred_skill": "breakdown",
    },
}


class CandidateIdea(BaseModel):
    title: str
    category: str
    concept: str
    mood: MoodKey = "cozy_slice_of_life"
    scores: ScoreBreakdown


class IdeaBatchResponse(BaseModel):
    candidates: list[CandidateIdea] = Field(min_length=2, max_length=6)


@dataclass(frozen=True)
class DirectedEpisodePlan:
    idea_title: str
    idea_category: str
    idea_concept: str
    dedup_hash: str
    score_total: float
    score_status: str
    mood: MoodKey
    skill_name: str
    lighting_rig: str
    camera_rig: str
    camera_sequence: list[str]
    particles: str
    pacing: str
    palette: dict[str, str]
    channel_handle: str
    character_name: str
    character_prompt: str


def _extract_json(raw: str) -> dict[str, Any]:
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


class DirectorEngine:
    def __init__(self, router: ModelRouter) -> None:
        self._router = router

    async def brainstorm_and_select(
        self,
        niche: Literal["girls", "animals"],
        brand_profile: dict[str, Any],
        character_name: str,
        character_prompt: str,
        recent_titles: list[str],
        forced_topic: str | None = None,
    ) -> DirectedEpisodePlan:
        palette = dict(brand_profile["palette"])
        allowed_skills = list(brand_profile.get("allowed_skills") or ["low-poly"])
        handle = str(brand_profile["channel_handle"])
        sig_style = str(brand_profile["signature_style"])

        if forced_topic and forced_topic.strip().lower() not in ("", "auto"):
            chosen_mood: MoodKey = random.choice(list(MOOD_VISUAL_PRESETS.keys()))
            preset = MOOD_VISUAL_PRESETS[chosen_mood]
            skill = preset["preferred_skill"] if preset["preferred_skill"] in allowed_skills else allowed_skills[0]
            return DirectedEpisodePlan(
                idea_title=forced_topic.strip()[:90],
                idea_category="custom_prompt",
                idea_concept=forced_topic.strip(),
                dedup_hash=compute_dedup_hash(niche, forced_topic, forced_topic),
                score_total=80.0,
                score_status="priority",
                mood=chosen_mood,
                skill_name=skill,
                lighting_rig=preset["lighting_rig"],
                camera_rig=preset["camera_rig"],
                camera_sequence=preset["camera_sequence"],
                particles=preset["particles"],
                pacing=preset["pacing"],
                palette=palette,
                channel_handle=handle,
                character_name=character_name,
                character_prompt=character_prompt,
            )

        situational_seeds = random.sample(
            [
                "midnight household object mystery",
                "unexpected rainy day discovery",
                "funny social misunderstanding",
                "tiny everyday triumph with a twist",
                "cozy ritual interrupted by surprise",
                "dramatic overreaction to something harmless",
            ],
            3,
        )
        avoid_list = "; ".join(recent_titles[:12]) if recent_titles else "none yet"
        prompt = (
            f'Channel: {brand_profile["display_name"]} ({handle}), Niche: {niche}.\n'
            f'Recurring Hero: {character_name} ({character_prompt}).\n'
            f'Channel Aesthetic: {sig_style}.\n'
            f'Avoid repeating these recent topics: {avoid_list}.\n'
            f'Explore diverse situations inspired by: {", ".join(situational_seeds)}.\n'
            'Generate 4 distinct original 15-second TikTok story ideas and score each strictly.\n'
            'Allowed moods: late_night_mystery, chaotic_comedy, cozy_slice_of_life, heartwarming_twist, cinematic_reveal.\n'
            'Return ONLY valid JSON:\n'
            '{"candidates":[{"title":"...","category":"...","concept":"2 sentence plot with twist",'
            '"mood":"late_night_mystery","scores":{"hook_potential":17,"emotional_appeal":13,"originality":13,'
            '"watch_potential":13,"replay_potential":8,"share_potential":8,"story_clarity":9,"production_cost":4}}]}'
        )

        # Шлюз иногда отвечает пустым или не-JSON текстом: повторяем и показываем ответ в логе
        attempts = ["claude-haiku-4-5", "claude-haiku-4-5", "deepseek-v4.1-flash-1017"]
        batch: IdeaBatchResponse | None = None
        for attempt, model in enumerate(attempts, start=1):
            resp = await self._router.run_text(
                TextGenerationRequest(
                    prompt=prompt,
                    system_prompt="You are a creative TikTok channel showrunner. Output ONLY compact RFC 8259 JSON. Girls must be fictional adults 21+. Animals zero harm.",
                    model=model,
                    max_tokens=2000,
                    temperature=0.65,
                ),
                scope=niche,
            )
            try:
                batch = IdeaBatchResponse.model_validate(_extract_json(resp.text or ""))
                break
            except ValueError as err:  # JSONDecodeError и ValidationError
                print(
                    f"  [director retry {attempt}/{len(attempts)}] model={resp.model} "
                    f"out_tokens={resp.output_tokens} error={type(err).__name__} "
                    f"raw={(resp.text or '')[:400]!r}"
                )
        if batch is None:
            raise RuntimeError("Director: no valid idea JSON from LLM, see raw responses above.")

        # Выбираем лучший недублирующийся сюжет
        recent_hashes = {compute_dedup_hash(niche, t, t) for t in recent_titles}
        ranked = sorted(batch.candidates, key=lambda c: c.scores.total, reverse=True)
        chosen = ranked[0]
        for cand in ranked:
            if compute_dedup_hash(niche, cand.title, cand.concept) not in recent_hashes:
                chosen = cand
                break

        preset = MOOD_VISUAL_PRESETS[chosen.mood]
        skill = preset["preferred_skill"] if preset["preferred_skill"] in allowed_skills else allowed_skills[0]
        total = chosen.scores.total
        return DirectedEpisodePlan(
            idea_title=chosen.title,
            idea_category=chosen.category,
            idea_concept=chosen.concept,
            dedup_hash=compute_dedup_hash(niche, chosen.title, chosen.concept),
            score_total=total,
            score_status=classify_idea_score(total),
            mood=chosen.mood,
            skill_name=skill,
            lighting_rig=preset["lighting_rig"],
            camera_rig=preset["camera_rig"],
            camera_sequence=preset["camera_sequence"],
            particles=preset["particles"],
            pacing=preset["pacing"],
            palette=palette,
            channel_handle=handle,
            character_name=character_name,
            character_prompt=character_prompt,
        )