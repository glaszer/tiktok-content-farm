from decimal import Decimal
import httpx
from providers.base import ProviderError, TextGenerationRequest, TextGenerationResponse

VERIFIED_TRIKLZ27_ROLES = {
    "fast_scoring": "claude-haiku-4-5",
    "script_creative": "claude-sonnet-5",
    "storytelling": "claude-fable-5-2",
    "deep_editorial": "claude-opus-5-5",
    "vision_qa": "nemotron-3.5-super-vl",
}


def _supports_custom_temperature(model_id: str) -> bool:
    lower = model_id.lower()
    return not (lower.startswith("claude-fable") or lower.startswith("gpt-6"))


class Triklz27Client:
    name = "triklz27"

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://triklz27.ru/v1",
        protocol: str = "openai",
        timeout_sec: float = 300.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._base_url = base_url.rstrip("/")
        self._protocol = protocol
        self._timeout = httpx.Timeout(timeout_sec, connect=30.0, read=timeout_sec, write=60.0)
        self._transport = transport

    async def generate_text(self, req: TextGenerationRequest) -> TextGenerationResponse:
        if not self._api_key:
            raise ProviderError(self.name, "TRIKLZ27_API_KEY is missing.", retryable=False)

        safe_max_tokens = max(16, req.max_tokens)

        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            if self._protocol == "anthropic":
                return await self._call_anthropic(client, req, safe_max_tokens)
            return await self._call_openai(client, req, safe_max_tokens)

    async def _call_openai(
        self, client: httpx.AsyncClient, req: TextGenerationRequest, max_tokens: int
    ) -> TextGenerationResponse:
        messages: list[dict[str, object]] = []
        if req.system_prompt:
            messages.append({"role": "system", "content": req.system_prompt})

        if req.image_base64:
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": req.prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{req.image_base64}"}},
                    ],
                }
            )
        else:
            messages.append({"role": "user", "content": req.prompt})

        payload: dict[str, object] = {
            "model": req.model,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        if _supports_custom_temperature(req.model):
            payload["temperature"] = req.temperature

        resp = await client.post(
            f"{self._base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json=payload,
        )
        if resp.status_code == 400 and "temperature" in resp.text.lower() and "temperature" in payload:
            payload.pop("temperature", None)
            resp = await client.post(
                f"{self._base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=payload,
            )

        if resp.status_code >= 400:
            raise ProviderError(
                self.name,
                f"HTTP {resp.status_code}: {resp.text[:250]}",
                status_code=resp.status_code,
                retryable=resp.status_code in (429, 500, 502, 503, 504),
            )

        body = resp.json()
        text = body["choices"][0]["message"]["content"]
        usage = body.get("usage", {})
        return TextGenerationResponse(
            provider=self.name,
            model=body.get("model", req.model),
            text=text,
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
            cost_usd=Decimal("0.0000"),
        )

    async def _call_anthropic(
        self, client: httpx.AsyncClient, req: TextGenerationRequest, max_tokens: int
    ) -> TextGenerationResponse:
        content: list[dict[str, object]] = [{"type": "text", "text": req.prompt}]
        if req.image_base64:
            content.append(
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/jpeg", "data": req.image_base64},
                }
            )

        payload: dict[str, object] = {
            "model": req.model,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": content}],
        }
        if _supports_custom_temperature(req.model):
            payload["temperature"] = req.temperature
        if req.system_prompt:
            payload["system"] = req.system_prompt

        resp = await client.post(
            f"{self._base_url}/messages",
            headers={"x-api-key": self._api_key, "anthropic-version": "2023-06-01"},
            json=payload,
        )
        if resp.status_code == 400 and "temperature" in resp.text.lower() and "temperature" in payload:
            payload.pop("temperature", None)
            resp = await client.post(
                f"{self._base_url}/messages",
                headers={"x-api-key": self._api_key, "anthropic-version": "2023-06-01"},
                json=payload,
            )

        if resp.status_code >= 400:
            raise ProviderError(
                self.name,
                f"HTTP {resp.status_code}: {resp.text[:250]}",
                status_code=resp.status_code,
                retryable=resp.status_code in (429, 500, 502, 503, 504),
            )

        body = resp.json()
        text_blocks = [b["text"] for b in body.get("content", []) if b.get("type") == "text"]
        usage = body.get("usage", {})
        return TextGenerationResponse(
            provider=self.name,
            model=body.get("model", req.model),
            text="\n".join(text_blocks),
            input_tokens=int(usage.get("input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
            cost_usd=Decimal("0.0000"),
        )