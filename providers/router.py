from decimal import Decimal
from uuid import UUID
from backend.services.budget import BudgetController, BudgetScope
from providers.base import (
    ImageGenerationRequest,
    ImageGenerationResponse,
    ImageProvider,
    ProviderError,
    TTSProvider,
    TTSRequest,
    TTSResponse,
    TextGenerationRequest,
    TextGenerationResponse,
    TextProvider,
)


class ModelRouter:
    def __init__(
        self,
        budget: BudgetController,
        text_providers: list[TextProvider],
        image_providers: list[ImageProvider],
        tts_providers: list[TTSProvider],
    ) -> None:
        self._budget = budget
        self._text_providers = text_providers
        self._image_providers = image_providers
        self._tts_providers = tts_providers

    async def run_text(
        self,
        req: TextGenerationRequest,
        scope: BudgetScope = "global",
        estimated_cost_usd: Decimal = Decimal("0.0000"),
        task_id: UUID | None = None,
    ) -> TextGenerationResponse:
        res_id = await self._budget.reserve(scope, estimated_cost_usd, task_id=task_id)
        last_error: Exception | None = None
        try:
            for provider in self._text_providers:
                try:
                    result = await provider.generate_text(req)
                    await self._budget.commit(res_id, result.cost_usd)
                    return result
                except ProviderError as err:
                    last_error = err
            raise ProviderError("router", f"All text providers failed. Last: {last_error}")
        except Exception:
            await self._budget.release(res_id)
            raise

    async def run_image(
        self,
        req: ImageGenerationRequest,
        scope: BudgetScope = "global",
        estimated_cost_usd: Decimal = Decimal("0.0000"),
        task_id: UUID | None = None,
    ) -> ImageGenerationResponse:
        res_id = await self._budget.reserve(scope, estimated_cost_usd, task_id=task_id)
        last_error: Exception | None = None
        try:
            for provider in self._image_providers:
                try:
                    result = await provider.generate_image(req)
                    await self._budget.commit(res_id, result.cost_usd)
                    return result
                except ProviderError as err:
                    last_error = err
            raise ProviderError("router", f"All image providers failed. Last: {last_error}")
        except Exception:
            await self._budget.release(res_id)
            raise

    async def run_tts(
        self,
        req: TTSRequest,
        scope: BudgetScope = "global",
        estimated_cost_usd: Decimal = Decimal("0.0000"),
        task_id: UUID | None = None,
    ) -> TTSResponse:
        res_id = await self._budget.reserve(scope, estimated_cost_usd, task_id=task_id)
        last_error: Exception | None = None
        try:
            for provider in self._tts_providers:
                try:
                    result = await provider.synthesize(req)
                    await self._budget.commit(res_id, result.cost_usd)
                    return result
                except ProviderError as err:
                    last_error = err
            raise ProviderError("router", f"All TTS providers failed. Last: {last_error}")
        except Exception:
            await self._budget.release(res_id)
            raise