from abc import ABC, abstractmethod
from typing import Protocol


class AIProvider(ABC):
    @abstractmethod
    def generate_json(self, prompt: str) -> dict:
        pass

    @abstractmethod
    def summarize(self, text: str, title: str = '') -> str:
        pass

    def generate_json_from_images(self, prompt: str, images: list[tuple[bytes, str]]) -> dict:
        raise NotImplementedError(f'{self.name} cannot read images')

    @property
    @abstractmethod
    def name(self) -> str:
        pass


class GeminiProvider(AIProvider):
    def __init__(self):
        from .gemini_client import generate_json
        self._generate_json_fn = generate_json

    def generate_json(self, prompt: str) -> dict:
        return self._generate_json_fn(prompt)

    def generate_json_from_images(self, prompt: str, images: list[tuple[bytes, str]]) -> dict:
        return self._generate_json_fn(prompt, images=images)

    def summarize(self, text: str, title: str = '') -> str:
        from .gemini import summarize_with_gemini
        return summarize_with_gemini(text, title)

    @property
    def name(self) -> str:
        return 'gemini'


class CustomModelProvider(AIProvider):
    def generate_json(self, prompt: str) -> dict:
        raise NotImplementedError(
            'CustomModelProvider.generate_json() not implemented. '
            'Configure your model endpoint in settings.CUSTOM_MODEL_ENDPOINT'
        )

    def summarize(self, text: str, title: str = '') -> str:
        raise NotImplementedError(
            'CustomModelProvider.summarize() not implemented. '
            'Configure your model endpoint in settings.CUSTOM_MODEL_ENDPOINT'
        )

    @property
    def name(self) -> str:
        return 'custom_model'


def get_ai_provider() -> AIProvider:
    from django.conf import settings

    provider_name = getattr(settings, 'AI_PROVIDER', 'gemini').lower()

    if provider_name == 'ollama':
        from .ollama_provider import OllamaProvider
        return OllamaProvider(
            base_url=getattr(settings, 'OLLAMA_BASE_URL', None),
            model=getattr(settings, 'OLLAMA_MODEL', None),
            timeout=getattr(settings, 'OLLAMA_TIMEOUT', None),
        )
    elif provider_name == 'custom':
        return CustomModelProvider()
    elif provider_name == 'gemini':
        return GeminiProvider()
    else:
        raise ValueError(f'Unknown AI provider: {provider_name}')
