import base64
from decimal import Decimal
import httpx
from providers.base import (
    ImageGenerationRequest,
    ImageGenerationResponse,
    ProviderError,
    TextGenerationRequest,
    TextGenerationResponse,
)


class CloudflareWorkersAIProvider:
    name = "cloudflare_workers_ai"

    def __init__(
        self,
        account_id: str,
        api_token: str,
        timeout_sec: float = 90.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._account_id = account_id.strip()
        self._api_token = api_token.strip()
        self._timeout = timeout_sec
        self._transport = transport

    def _ensure_creds(self) -> None:
        if not self._account_id or not self._api_token:
            raise ProviderError(self.name, "CF_ACCOUNT_ID or CF_API_TOKEN is missing.", retryable=False)

    async def generate_image(self, req: ImageGenerationRequest) -> ImageGenerationResponse:
        self._ensure_creds()
        url = f"https://api.cloudflare.com/client/v4/accounts/{self._account_id}/ai/run/{req.model}"

        # FLUX.2 klein на Workers AI принимает строго multipart/form-data
        files: list[tuple[str, tuple[str | None, bytes | str, str | None]]] = [
            ("prompt", (None, req.prompt, None)),
            ("width", (None, str(req.width), None)),
            ("height", (None, str(req.height), None)),
        ]
        for idx, ref_bytes in enumerate(req.reference_images[:4]):
            files.append((f"input_image_{idx}", (f"ref_{idx}.png", ref_bytes, "image/png")))

        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            resp = await client.post(
                url,
                headers={"Authorization": f"Bearer {self._api_token}"},
                files=files,
            )

        if resp.status_code >= 400:
            raise ProviderError(
                self.name,
                f"HTTP {resp.status_code}: {resp.text[:250]}",
                status_code=resp.status_code,
                retryable=resp.status_code in (429, 500, 502, 503, 504),
            )

        body = resp.json()
        if not body.get("success", True):
            raise ProviderError(self.name, f"Cloudflare error: {body.get('errors')}", retryable=True)

        b64_image = body["result"]["image"]
        return ImageGenerationResponse(
            provider=self.name,
            model=req.model,
            image_bytes=base64.b64decode(b64_image),
            mime_type="image/png",
            cost_usd=Decimal("0.0000"),
            metadata={"width": req.width, "height": req.height},
        )

    async def generate_text(self, req: TextGenerationRequest) -> TextGenerationResponse:
        self._ensure_creds()
        fallback_model = "@cf/zai-org/glm-4.7-flash"
        url = f"https://api.cloudflare.com/client/v4/accounts/{self._account_id}/ai/run/{fallback_model}"

        messages = []
        if req.system_prompt:
            messages.append({"role": "system", "content": req.system_prompt})
        messages.append({"role": "user", "content": req.prompt})

        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            resp = await client.post(
                url,
                headers={"Authorization": f"Bearer {self._api_token}"},
                json={"messages": messages, "max_tokens": req.max_tokens},
            )

        if resp.status_code >= 400:
            raise ProviderError(
                self.name,
                f"HTTP {resp.status_code}: {resp.text[:250]}",
                status_code=resp.status_code,
                retryable=resp.status_code in (429, 500, 502, 503, 504),
            )

        body = resp.json()
        text = body.get("result", {}).get("response", "")
        return TextGenerationResponse(
            provider=self.name,
            model=fallback_model,
            text=text,
            cost_usd=Decimal("0.0000"),
        )