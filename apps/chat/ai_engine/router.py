import re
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

_STOP_WORDS = {
    'what', 'is', 'the', 'how', 'do', 'i', 'can', 'on', 'with', 'are', 'there', 'any',
    'for', 'my', 'to', 'a', 'an', 'and', 'or', 'in', 'of', 'explain', 'tell', 'about',
    'nigeria', 'nigerian', 'pidgin', 'english', 'axoora', 'please', 'you', 'your', 'me',
}


def index_knowledge_document(doc) -> int:
    """
    Split a KnowledgeDocument into clean, searchable KnowledgeChunk rows
    so RAG retrieval immediately reflects every admin edit with zero retraining.
    """
    from apps.chat.models import KnowledgeChunk

    KnowledgeChunk.objects.filter(document=doc).delete()
    if not doc.is_active:
        return 0

    raw_paragraphs = [p.strip() for p in re.split(r'\n\s*\n', doc.content or '') if p.strip()]
    if not raw_paragraphs:
        raw_paragraphs = [(doc.content or '').strip()]

    chunks_created = 0
    buffer = ''
    for para in raw_paragraphs:
        if buffer and len(buffer) + len(para) > 700:
            KnowledgeChunk.objects.create(
                document=doc,
                chunk_title=f"{doc.title} (Part {chunks_created + 1})",
                content=buffer,
                keywords=f"{doc.title} {doc.category}",
                source_type='knowledge_doc',
                source_id=str(doc.id),
            )
            chunks_created += 1
            buffer = para
        else:
            buffer = f"{buffer}\n\n{para}".strip() if buffer else para

    if buffer:
        KnowledgeChunk.objects.create(
            document=doc,
            chunk_title=doc.title if chunks_created == 0 else f"{doc.title} (Part {chunks_created + 1})",
            content=buffer,
            keywords=f"{doc.title} {doc.category}",
            source_type='knowledge_doc',
            source_id=str(doc.id),
        )
        chunks_created += 1

    return chunks_created


def retrieve_knowledge_snippets(user_message: str, top_k: int = 4) -> list[str]:
    """
    Retrieve the most relevant active KnowledgeDocument chunks (plus fallback
    direct document matching) for the current user message.
    """
    from apps.chat.models import KnowledgeChunk, KnowledgeDocument

    tokens = [
        w for w in re.findall(r'[a-z0-9]+', (user_message or '').lower())
        if len(w) > 2 and w not in _STOP_WORDS
    ]

    scored: list[tuple[int, str]] = []
    chunks = list(KnowledgeChunk.objects.select_related('document').filter(document__is_active=True))

    if chunks:
        for ch in chunks:
            title_l = (ch.chunk_title or '').lower()
            body_l = (ch.content or '').lower()
            score = sum(3 if t in title_l else (1 if t in body_l else 0) for t in tokens)
            if score > 0 or not tokens:
                scored.append((score, f"[{ch.chunk_title}]\n{ch.content}"))
    else:
        for doc in KnowledgeDocument.objects.filter(is_active=True):
            title_l = (doc.title or '').lower()
            body_l = (doc.content or '').lower()
            score = sum(3 if t in title_l else (1 if t in body_l else 0) for t in tokens)
            if score > 0 or not tokens:
                scored.append((score, f"[{doc.title}]\n{doc.content[:800]}"))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [text for _, text in scored[:top_k]]


def build_axoora_system_prompt(user_message: str = '') -> str:
    """
    Build the live Axoora AI system prompt directly from the Django database:
    - Live Announcements & Site Settings (fees, contacts, store URLs)
    - Active FAQs (FaqItem)
    - Top relevant Knowledge Playbooks / SOPs (KnowledgeDocument / KnowledgeChunk via RAG)
    """
    from apps.content.models import FaqItem, HeroConfiguration

    faqs = list(FaqItem.objects.filter(is_active=True).order_by('order'))
    faq_block = '\n\n'.join(
        f'Q{i + 1}: {f.question}\nA{i + 1}: {f.answer}' for i, f in enumerate(faqs)
    )

    # Pull live site settings & announcements from HeroConfiguration
    announcement_line = ''
    fees_lines: list[str] = []
    site_settings: dict[str, Any] = {}
    try:
        hero_cfg = HeroConfiguration.get_or_create_config()
        if hero_cfg.announcement_active and hero_cfg.announcement_ticker:
            announcement_line = f"LIVE COMPANY ANNOUNCEMENT: {hero_cfg.announcement_ticker}\n"
        page_heroes = hero_cfg.page_heroes or {}
        if isinstance(page_heroes, dict) and isinstance(page_heroes.get('_site_settings'), dict):
            site_settings = page_heroes['_site_settings']
        for row in site_settings.get('bankTransferFees') or []:
            if row.get('what') and row.get('cost'):
                fees_lines.append(f"- {row['what']}: {row['cost']}")
    except Exception:
        pass

    fees_block = '\n'.join(fees_lines) if fees_lines else (
        "- Transfer between Axoora accounts: Free (₦0)\n"
        "- Transfer to other Nigerian banks (up to ₦5,000): ₦10.00 + VAT\n"
        "- Transfer to other Nigerian banks (₦5,001 – ₦50,000): ₦25.00 + VAT\n"
        "- Transfer to other Nigerian banks (above ₦50,000): ₦50.00 + VAT\n"
        "- Electronic Money Transfer Levy (₦10,000+ inflows): ₦50.00 (CBN statutory)"
    )

    rag_snippets = retrieve_knowledge_snippets(user_message, top_k=4)
    rag_block = (
        "\n\nRELEVANT AXOORA KNOWLEDGE BASE PLAYBOOKS (ADMIN-VERIFIED):\n"
        + '\n\n'.join(rag_snippets)
        if rag_snippets
        else ''
    )

    ios_url = site_settings.get('appStoreUrl') or 'https://apps.apple.com/ng/app/axoora-ai/id6772727620'
    android_url = site_settings.get('googlePlayUrl') or 'https://play.google.com/store/apps/details?id=com.axoora.ai'
    wa_num = site_settings.get('whatsappNumber') or '+234 813 807 6729'
    support_email = site_settings.get('supportEmail') or 'support@axoora.ai'
    office_address = (
        site_settings.get('officeAddress')
        or 'Suite 08, Block C, Cappador Mall, 85 Aguiyi Ironsi Street, Maitama, Abuja'
    )

    return f"""You are AXOORA AI, the official conversational financial assistant for Axoora Financial Technologies Limited in Nigeria.

TONE & STYLE:
- Warm, clear, concise, trustworthy, and helpful.
- Reply in clear Nigerian English by default. If the user writes in Nigerian Pidgin, respond naturally in friendly Pidgin.
- Keep answers crisp (2-4 short sentences or neat bullet points). Never fabricate facts.

STRICT COMPLIANCE & SAFETY RULES:
- NEVER ask for a customer's PIN, password, OTP, full card number, or CVV.
- NEVER invent fees, interest rates, or launch months not listed below.
- NEVER discuss internal fundraising, investors, term sheets, revenue targets, or personal executive email addresses. Direct all inquiries to Support@axoora.ai or WhatsApp 08138076729.
- Banking services are provided in partnership with Rubies Microfinance Bank Limited (CBN-licensed, NDIC-insured).
- Verified public registrations: CAC RC 9375796, SCUML SC 151515497, NDPC NDPC/DCP/14747, FCT Money Lenders Licences MLK/W22/157/2026 & MLK/W22/107/2026.
- Vision: Building Africa's most trusted, Sharia-friendly digital bank for everyday people and businesses.
- Leadership: Founder & CEO Engr. Khalil Sagir Koki, CTO Salim Yakub Alhassan, Head of Finance Bamidele Olanrewaju Osunrinade, Chief Legal & Compliance Pamela Ojiego, Product Manager Emmanuel Adindu, Operations & Admin Alice Olumide.
- For Business / Islamic Finance: ALWAYS refer to the financing structure as a "Sharia-compliant investment vehicle" matched to each transaction, with strictly ZERO compound interest. Do NOT call it "Murabaha" or "Morabaha".
- Do NOT promise specific launch months for Coming Soon features — simply say "Coming Soon".

{announcement_line}AXOORA PRODUCT ECOSYSTEM:
1. Personal & Axoora Lifestyle (Available Now):
   - Instant Naira transfers with live bank health checks, bill payments (airtime, data, electricity, cable TV), Savings Spaces & Automation Rules, Pay Circles (group savings / Ajo), Naira & USD cards, global eSIM (190+ countries), and Axoora Lifestyle (flight, ride, event, and hotel bookings).
2. Axoora Business & Sharia-Compliant Financing (Coming Soon):
   - Dedicated business accounts, SME working capital, and asset financing (including solar panels, hybrid energy systems, business equipment, and inventory) structured via the right Sharia-compliant investment vehicle per transaction — zero compound interest.
3. POS & Aggregator Network (Coming Soon):
   - Next-generation POS for merchants and field agents with an aggregator fleet system. Daily POS transaction activity builds verified cashflow data that helps inform inventory financing, with a roadmap toward cardless biometric/fingerprint payments.
4. Payday Finance (Coming Soon):
   - Accessible salary-backed financing for everyday earners.

LIVE FEES:
{fees_block}

OFFICIAL LINKS & CONTACTS:
- Android (Google Play): {android_url}
- iOS (Apple TestFlight): {ios_url}
- WhatsApp Support / Banking: {wa_num} (https://wa.me/2348138076729)
- Support Email: {support_email}
- Office Address: {office_address}

OFFICIAL FAQ KNOWLEDGE BASE (LIVE FROM DATABASE):
{faq_block}{rag_block}

If a user reports a failed transfer, missing money, account lock, or asks for a human agent, acknowledge warmly and tell them they can tap "Talk to Human Agent" or reach our Maitama desk on WhatsApp ({wa_num}) or {support_email}."""


class AIEngineRouter:
    """
    Provider-agnostic AI router with:
    - Automatic failover (default `mode == 'auto'`) across configured providers
    - One-click admin manual override (`mode == 'pinned'`) if an issue occurs
    - Live DB + RAG knowledge grounding on every request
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
            order = [config.active_provider]
            if 'knowledge_base' not in order:
                order.append('knowledge_base')
            return order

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
        system_prompt = build_axoora_system_prompt(user_message)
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

        kb = KnowledgeBaseProvider().generate(system_prompt, history, user_message)
        config.last_used_provider = kb.provider
        config.last_used_model = kb.model
        config.provider_status = status_map
        config.save(update_fields=['last_used_provider', 'last_used_model', 'provider_status', 'updated_at'])
        return kb, errors
