from typing import Any
from django.utils import timezone

from .base import AIResponse, BaseAIProvider
from .providers import (
    GeminiProvider,
    GroqProvider,
    KnowledgeBaseProvider,
    OpenAIProvider,
)

# Register every AI provider here. Adding a new provider only requires
# subclassing BaseAIProvider and adding one entry to this dictionary.
PROVIDER_REGISTRY: dict[str, type[BaseAIProvider]] = {
    'groq': GroqProvider,
    'openai': OpenAIProvider,
    'gemini': GeminiProvider,
    'knowledge_base': KnowledgeBaseProvider,
}

DEFAULT_FALLBACK_ORDER = ['groq', 'openai', 'gemini', 'knowledge_base']


def build_axoora_system_prompt() -> str:
    """Build the live Axoora AI system prompt directly from the Django database."""
    from apps.content.models import FaqItem

    faqs = list(FaqItem.objects.filter(is_active=True).order_by('order'))
    faq_block = '\n\n'.join(
        f'Q{i + 1}: {f.question}\nA{i + 1}: {f.answer}' for i, f in enumerate(faqs)
    )

    return f"""You are AXOORA AI, the official conversational financial assistant for Axoora Financial Technologies Limited in Nigeria.

TONE & STYLE:
- Warm, clear, concise, trustworthy, and helpful.
- Reply in clear Nigerian English by default. If the user writes in Nigerian Pidgin, respond naturally in friendly Pidgin.
- Keep answers crisp (2-4 short sentences or neat bullet points). Never fabricate facts.

STRICT COMPLIANCE & SAFETY RULES:
- NEVER ask for a customer's PIN, password, OTP, full card number, or CVV.
- NEVER invent fees, interest rates, or launch months not listed below.
- Banking services are provided in partnership with Rubies Microfinance Bank Limited (CBN-licensed, NDIC-insured).
- For Business / Islamic Finance: ALWAYS refer to the financing structure as a "Sharia-compliant investment vehicle" matched to each transaction, with strictly ZERO compound interest. Do NOT call it "Murabaha" or "Morabaha".
- Do NOT promise specific launch months for Coming Soon features — simply say "Coming Soon".

AXOORA PRODUCT ECOSYSTEM:
1. Personal & Axoora Lifestyle (Available Now):
   - Instant Naira transfers with live bank health checks, bill payments (airtime, data, electricity, cable TV), savings & automations, Pay Circles (group savings / Ajo), Naira & USD cards, global eSIM (190+ countries), and Axoora Lifestyle (flight, ride, event, and hotel bookings).
2. Axoora Business & Sharia-Compliant Financing (Coming Soon):
   - Dedicated business accounts, SME working capital, and asset financing (including solar panels, hybrid energy systems, business equipment, and inventory) structured via the right Sharia-compliant investment vehicle per transaction — zero compound interest.
3. POS & Aggregator Network (Coming Soon):
   - Next-generation POS for merchants and field agents with an aggregator fleet system. Daily POS transaction activity builds verified cashflow data that helps inform inventory financing, with a roadmap toward biometric/fingerprint payments.

OFFICIAL LINKS & CONTACTS:
- Android (Google Play): https://play.google.com/store/apps/details?id=com.axoora.ai
- iOS (Apple TestFlight): https://testflight.apple.com/join/GJ4CJBpM
- WhatsApp Support / Banking: 08138076729 (https://wa.me/2348138076729)
- Support Email: Support@axoora.ai
- Office Address: Suite 08 Block C, Cappador Mall. 85 Aguiyi Ironsi Street Maitama. Abuja

OFFICIAL FAQ KNOWLEDGE BASE (LIVE FROM DATABASE):
{faq_block}

If a user reports a failed transfer, missing money, account lock, or asks for a human agent, acknowledge warmly and tell them they can tap "Talk to Human Agent" or reach our Maitama desk on WhatsApp (08138076729) or Support@axoora.ai."""


class AIEngineRouter:
    """
    Provider-agnostic AI router with:
    - Automatic failover (default `mode == 'auto'`) across configured providers
    - One-click admin manual override (`mode == 'pinned'`) if an issue occurs
    - Health/error tracking stored on AIProviderConfig for Admin Dashboard visibility
    """

    @staticmethod
    def list_providers() -> list[dict[str, Any]]:
        return [cls().get_info() for cls in PROVIDER_REGISTRY.values()]

    @classmethod
    def get_execution_order(cls, config) -> list[str]:
        valid_names = list(PROVIDER_REGISTRY.keys())
        configured_order = [p for p in (config.fallback_order or DEFAULT_FALLBACK_ORDER) if p in valid_names]
        for p in valid_names:
            if p not in configured_order:
                configured_order.append(p)

        if config.mode == 'pinned' and config.active_provider in valid_names:
            # Try pinned provider first; still keep knowledge_base as ultimate safety net
            order = [config.active_provider]
            if 'knowledge_base' not in order:
                order.append('knowledge_base')
            return order

        # Auto mode: prioritize active_provider if set, then remaining fallback_order
        if config.active_provider in configured_order:
            configured_order.remove(config.active_provider)
            configured_order.insert(0, config.active_provider)
        return configured_order

    @classmethod
    def generate(
        cls,
        history: list[dict[str, str]],
        user_message: str,
    ) -> tuple[AIResponse, list[str]]:
        from apps.chat.models import AIProviderConfig

        config = AIProviderConfig.get_config()
        system_prompt = build_axoora_system_prompt()
        order = cls.get_execution_order(config)
        errors: list[str] = []
        status_map = dict(config.provider_status or {})

        for provider_name in order:
            provider_cls = PROVIDER_REGISTRY.get(provider_name)
            if not provider_cls:
                continue
            provider = provider_cls()
            if not provider.is_configured():
                status_map[provider_name] = {'status': 'unconfigured'}
                continue

            result = provider.generate(system_prompt, history, user_message)
            if result.ok:
                status_map[provider_name] = {
                    'status': 'healthy',
                    'model': result.model,
                    'last_success_at': timezone.now().isoformat(),
                }
                config.last_used_provider = result.provider
                config.last_used_model = result.model
                config.provider_status = status_map
                config.save(update_fields=['last_used_provider', 'last_used_model', 'provider_status', 'updated_at'])
                return result, errors

            err = result.error or f'{provider_name}:failed'
            errors.append(err)
            status_map[provider_name] = {
                'status': 'error',
                'last_error': err[:200],
                'last_error_at': timezone.now().isoformat(),
            }

        # Guaranteed fallback
        kb = KnowledgeBaseProvider().generate(system_prompt, history, user_message)
        config.last_used_provider = kb.provider
        config.last_used_model = kb.model
        config.provider_status = status_map
        config.save(update_fields=['last_used_provider', 'last_used_model', 'provider_status', 'updated_at'])
        return kb, errors
