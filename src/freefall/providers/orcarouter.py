"""OrcaRouter: one key, many models through an OpenAI-compatible Chat
Completions relay at https://api.orcarouter.ai/v1.

Spec `orcarouter:<model id>`, e.g. `orcarouter:openai/gpt-5.5`. The key comes
from ORCAROUTER_API_KEY (or the aliases in config.DEFAULT_KEY_ENVS).
"""

from __future__ import annotations

from .base import ProviderError
from .openai_compatible import OpenAICompatibleProvider

BASE_URL = "https://api.orcarouter.ai/v1"
KEY_ENV = "ORCAROUTER_API_KEY"


class OrcaRouterProvider(OpenAICompatibleProvider):
    vendor = "orcarouter"

    def headers(self) -> dict[str, str]:
        if not self._key:
            raise ProviderError(f"no OrcaRouter API key (set {KEY_ENV})")
        return super().headers()


def create(model: str, config) -> OrcaRouterProvider:
    return OrcaRouterProvider(model, config.api_key("orcarouter"), config.base_url("orcarouter") or BASE_URL)
