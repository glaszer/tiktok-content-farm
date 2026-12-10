from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import Any, Protocol


class ModelCapability(str, Enum):
    TEXT_GENERATION = "text_generation"
    VISION = "vision"
    IMAGE_GENERATION = "image_generation"
    TTS = "tts"


class ProviderError(Exception):
    def __init__(self, provider: str, message: str, status_code: int | None = None, retryable: bool = False) -> None:
        super().__init__(f"[{provider}] {message}")
        self.provider = provider
        self.status_code = status_code
        self.retryable = retryable


@dataclass(frozen=True)
class TextGenerationRequest:
    prompt: str
    system_prompt: str = ""
    model: str = "claude-haiku-4-5"
    max_tokens: int = 1200
    temperature: float = 0.7
    image_base64: str | None = None


@dataclass(frozen=True)
class TextGenerationResponse:
    provider: str
    model: str
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal = Decimal("0.0000")


@dataclass(frozen=True)
class ImageGenerationRequest:
    prompt: str
    width: int = 768
    height: int = 1344
    model: str = "@cf/black-forest-labs/flux-2-klein-4b"
    reference_images: list[bytes] = field(default_factory=list)


@dataclass(frozen=True)
class ImageGenerationResponse:
    provider: str
    model: str
    image_bytes: bytes
    mime_type: str = "image/png"
    cost_usd: Decimal = Decimal("0.0000")
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TTSRequest:
    text: str
    voice: str = "af_heart"
    speed: float = 1.0
    response_format: str = "wav"


@dataclass(frozen=True)
class TTSResponse:
    provider: str
    voice: str
    audio_bytes: bytes
    mime_type: str = "audio/wav"
    cost_usd: Decimal = Decimal("0.0000")


class TextProvider(Protocol):
    name: str
    async def generate_text(self, req: TextGenerationRequest) -> TextGenerationResponse: ...


class ImageProvider(Protocol):
    name: str
    async def generate_image(self, req: ImageGenerationRequest) -> ImageGenerationResponse: ...


class TTSProvider(Protocol):
    name: str
    async def synthesize(self, req: TTSRequest) -> TTSResponse: ...