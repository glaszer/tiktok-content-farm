import base64
from decimal import Decimal
import httpx
from providers.base import ImageGenerationRequest, ImageGenerationResponse, ProviderError


class NvidiaNIMImageProvider:
    name = "nvidia_nim"

    def __init__(
        self,
        api_key: str,
        model_slug: str = "black-forest-labs/flux-3-image-klein",
        timeout_sec: float = 90.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._model_slug = model_slug
        self._timeout = timeout_sec
        self._transport = transport

    async def generate_image(self, req: ImageGenerationRequest) -> ImageGenerationResponse:
        if not self._api_key:
            raise ProviderError(self.name, "NVIDIA_API_KEY is missing.", retryable=False)

        # Вертикальный размер <= 1,062,400 px для ограничений NVIDIA NIM Klein
        width = 768
        height = 1344
        url = f"https://ai.api.nvidia.com/v1/genai/{self._model_slug}"

        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            resp = await client.post(
                url,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
                json={
                    "prompt": req.prompt[:1900],
                    "width": width,
                    "height": height,
                    "seed": 0,
                    "steps": 25,
                },
            )

        if resp.status_code >= 400:
            raise ProviderError(
                self.name,
                f"HTTP {resp.status_code}: {resp.text[:250]}",
                status_code=resp.status_code,
                retryable=resp.status_code in (429, 500, 502, 503, 504),
            )

        body = resp.json()
        artifacts = body.get("artifacts") or []
        if not artifacts:
            raise ProviderError(self.name, "Empty artifacts returned by NVIDIA NIM.", retryable=True)

        first = artifacts[0]
        if first.get("finishReason") == "CONTENT_FILTERED":
            raise ProviderError(self.name, "NVIDIA NIM returned CONTENT_FILTERED.", status_code=400, retryable=True)

        b64_img = first.get("base64")
        if not b64_img:
            raise ProviderError(self.name, "Missing base64 field in NVIDIA NIM response.", retryable=True)

        return ImageGenerationResponse(
            provider=self.name,
            model=self._model_slug,
            image_bytes=base64.b64decode(b64_img),
            mime_type="image/jpeg",
            cost_usd=Decimal("0.0000"),
            metadata={"width": width, "height": height},
        )