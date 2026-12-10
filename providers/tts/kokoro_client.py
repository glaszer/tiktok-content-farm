from decimal import Decimal
import httpx
from providers.base import ProviderError, TTSRequest, TTSResponse


class KokoroTTSProvider:
    name = "kokoro_cpu"

    def __init__(
        self,
        base_url: str = "http://kokoro-tts:8880",
        timeout_sec: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_sec
        self._transport = transport

    async def synthesize(self, req: TTSRequest) -> TTSResponse:
        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            resp = await client.post(
                f"{self._base_url}/v1/audio/speech",
                json={
                    "model": "kokoro",
                    "input": req.text,
                    "voice": req.voice,
                    "speed": req.speed,
                    "response_format": req.response_format,
                },
            )

        if resp.status_code >= 400:
            raise ProviderError(
                self.name,
                f"HTTP {resp.status_code}: {resp.text[:250]}",
                status_code=resp.status_code,
                retryable=resp.status_code in (500, 502, 503, 504),
            )

        return TTSResponse(
            provider=self.name,
            voice=req.voice,
            audio_bytes=resp.content,
            mime_type=f"audio/{req.response_format}",
            cost_usd=Decimal("0.0000"),
        )