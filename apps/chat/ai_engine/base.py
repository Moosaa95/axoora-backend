from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class AIResponse:
    """Standardized response returned by every AI provider."""
    text: str | None = None
    provider: str = ''
    model: str = ''
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return bool(self.text and not self.error)


class BaseAIProvider(ABC):
    """
    Abstract base class for all Axoora AI providers.

    To add a new AI provider (e.g., Anthropic, DeepSeek, Mistral):
    1. Subclass BaseAIProvider
    2. Set `name`, `label`, and `env_var_names`
    3. Implement `is_configured()` and `generate(system_prompt, history, user_message)`
    4. Register the class in `PROVIDER_REGISTRY` inside `router.py`
    """

    name: str = ''
    label: str = ''
    env_var_names: tuple[str, ...] = ()

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if the provider has the required credentials/config to run."""

    @abstractmethod
    def generate(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        user_message: str,
    ) -> AIResponse:
        """Generate a response from the provider using uniform inputs and outputs."""

    def get_info(self) -> dict[str, Any]:
        """Metadata exposed to the Admin Dashboard provider switcher."""
        return {
            'name': self.name,
            'label': self.label,
            'configured': self.is_configured(),
            'env_vars': list(self.env_var_names),
        }
