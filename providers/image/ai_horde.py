import asyncio
import base64
from decimal import Decimal
import httpx
from providers.base import ImageGenerationRequest, ImageGenerationResponse, ProviderError


class AIHordeImageProvider:
    name = "ai_horde"

    def __init__(
        self,
        api_key: str = "0000000000",
        timeout_sec: float = 180.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = (api_key or "0000000000").strip()
        self._timeout = timeout_sec
        self._transport = transport

    async def generate_image(self, req: ImageGenerationRequest) -> ImageGenerationResponse:
        # Анонимный ключ 0000000000 ограничен <= 580x580; 384x576 даёт вертикальный формат (кратно 64)
        is_anon = self._api_key == "0000000000"
        width = 384 if is_anon else 576
        height = 576 if is_anon else 1024

        headers = {
            "apikey": self._api_key,
            "Client-Agent": "tiktok-content-farm:0.1:github-actions",
            "Content-Type": "application/json",
        }
        payload = {
            "prompt": req.prompt[:900],
            "nsfw": False,
            "censor_nsfw": True,
            "params": {
                "width": width,
                "height": height,
                "steps": 22,
                "n": 1,
            },
        }

        async with httpx.AsyncClient(timeout=30.0, transport=self._transport) as client:
            start_resp = await client.post(
                "https://aihorde.net/api/v2/generate/async",
                headers=headers,
                json=payload,
            )
            if start_resp.status_code >= 400:
                raise ProviderError(
                    self.name,
                    f"HTTP {start_resp.status_code}: {start_resp.text[:250]}",
                    status_code=start_resp.status_code,
                    retryable=start_resp.status_code in (429, 500, 502, 503, 504),
                )

            job_id = start_resp.json().get("id")
            if not job_id:
                raise ProviderError(self.name, "Missing job id from AI Horde.", retryable=True)

            deadline = asyncio.get_running_loop().time() + self._timeout
            while asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(5)
                poll_resp = await client.get(
                    f"https://aihorde.net/api/v2/generate/status/{job_id}",
                    headers={"Client-Agent": headers["Client-Agent"]},
                )
                if poll_resp.status_code >= 400:
                    continue

                status_body = poll_resp.json()
                if status_body.get("faulted"):
                    raise ProviderError(self.name, "AI Horde job faulted.", retryable=True)

                if status_body.get("done"):
                    generations = status_body.get("generations") or []
                    if not generations:
                        raise ProviderError(self.name, "AI Horde returned empty generations.", retryable=True)
                    first = generations[0]
                    if first.get("censored"):
                        raise ProviderError(self.name, "AI Horde censored the prompt.", status_code=400, retryable=True)

                    img_val = str(first.get("img") or "")
                    if img_val.startswith("http"):
                        dl = await client.get(img_val)
                        if dl.status_code >= 400:
                            raise ProviderError(self.name, f"Failed to download image: HTTP {dl.status_code}", retryable=True)
                        mime = dl.headers.get("content-type", "image/webp").split(";")[0].strip()
                        return ImageGenerationResponse(
                            provider=self.name,
                            model="aihorde-community",
                            image_bytes=dl.content,
                            mime_type=mime,
                            cost_usd=Decimal("0.0000"),
                            metadata={"width": width, "height": height},
                        )

                    return ImageGenerationResponse(
                        provider=self.name,
                        model="aihorde-community",
                        image_bytes=base64.b64decode(img_val),
                        mime_type="image/webp",
                        cost_usd=Decimal("0.0000"),
                        metadata={"width": width, "height": height},
                    )

        raise ProviderError(self.name, f"AI Horde timed out after {self._timeout}s.", retryable=True)