import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .base import AIResponse, BaseAIProvider


def _http_json(
    url: str,
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 18,
) -> tuple[int, dict[str, Any] | None, str]:
    """Zero-dependency HTTP JSON helper using Python stdlib urllib."""
    req_headers = {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'User-Agent': 'AxooraBackend/1.0 (https://axoora.ai)',
        **(headers or {}),
    }
    data = json.dumps(payload).encode('utf-8') if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers=req_headers,
        method='POST' if payload is not None else 'GET',
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', errors='replace')
            return resp.status, json.loads(raw), ''
    except urllib.error.HTTPError as e:
        err_body = ''
        try:
            err_body = e.read().decode('utf-8', errors='replace')[:180]
        except Exception:
            pass
        return e.code, None, f'http_{e.code}:{err_body}'
    except Exception as e:
        return 0, None, f'network_error:{e}'


class GroqProvider(BaseAIProvider):
    name = 'groq'
    label = 'Groq (Llama / Fast Free Tier)'
    env_var_names = ('GROQ_API_KEY',)

    def is_configured(self) -> bool:
        return bool(os.environ.get('GROQ_API_KEY', '').strip())

    def _discover_models(self, api_key: str) -> list[str]:
        candidates: list[str] = []
        explicit = os.environ.get('GROQ_MODEL', '').strip()
        if explicit:
            candidates.append(explicit)

        for default_model in (
            'llama-3.1-8b-instant',
            'meta-llama/llama-4-scout-17b-16e-instruct',
            'openai/gpt-oss-20b',
            'qwen/qwen3-32b',
            'llama-3.3-70b-versatile',
        ):
            if default_model not in candidates:
                candidates.append(default_model)

        status_code, data, _ = _http_json(
            'https://api.groq.com/openai/v1/models',
            headers={'Authorization': f'Bearer {api_key}'},
            timeout=8,
        )
        if status_code == 200 and isinstance(data, dict):
            for item in data.get('data') or []:
                mid = str(item.get('id') or '')
                if (
                    mid
                    and item.get('active', True) is not False
                    and not any(x in mid for x in ('whisper', 'tts', 'guard', 'safeguard'))
                    and mid not in candidates
                ):
                    candidates.append(mid)
        return candidates

    def generate(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        user_message: str,
    ) -> AIResponse:
        api_key = os.environ.get('GROQ_API_KEY', '').strip()
        if not api_key:
            return AIResponse(provider=self.name, error='not_configured')

        messages = [
            {'role': 'system', 'content': system_prompt},
            *[
                {
                    'role': 'assistant' if m.get('role') == 'assistant' else 'user',
                    'content': m.get('content', ''),
                }
                for m in history[-8:]
            ],
            {'role': 'user', 'content': user_message},
        ]

        last_err = 'groq:no_model_succeeded'
        for model in self._discover_models(api_key):
            code, data, err = _http_json(
                'https://api.groq.com/openai/v1/chat/completions',
                payload={
                    'model': model,
                    'messages': messages,
                    'temperature': 0.35,
                    'max_tokens': 360,
                },
                headers={'Authorization': f'Bearer {api_key}'},
            )
            if code == 200 and data:
                choices = data.get('choices') or []
                text = (choices[0].get('message', {}).get('content') or '').strip() if choices else ''
                if text:
                    return AIResponse(text=text, provider=self.name, model=model)
                last_err = f'groq({model}):empty_response'
            else:
                last_err = f'groq({model}):{err}'
                if code in (401, 402):
                    break

        return AIResponse(provider=self.name, error=last_err)


class OpenAIProvider(BaseAIProvider):
    name = 'openai'
    label = 'OpenAI (GPT-4o Mini)'
    env_var_names = ('OPENAI_API_KEY',)

    def is_configured(self) -> bool:
        return bool(os.environ.get('OPENAI_API_KEY', '').strip())

    def generate(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        user_message: str,
    ) -> AIResponse:
        api_key = os.environ.get('OPENAI_API_KEY', '').strip()
        if not api_key:
            return AIResponse(provider=self.name, error='not_configured')

        model = os.environ.get('OPENAI_MODEL', '').strip() or 'gpt-4o-mini'
        messages = [
            {'role': 'system', 'content': system_prompt},
            *[
                {
                    'role': 'assistant' if m.get('role') == 'assistant' else 'user',
                    'content': m.get('content', ''),
                }
                for m in history[-8:]
            ],
            {'role': 'user', 'content': user_message},
        ]

        code, data, err = _http_json(
            'https://api.openai.com/v1/chat/completions',
            payload={
                'model': model,
                'messages': messages,
                'temperature': 0.35,
                'max_tokens': 360,
            },
            headers={'Authorization': f'Bearer {api_key}'},
        )
        if code == 200 and data:
            choices = data.get('choices') or []
            text = (choices[0].get('message', {}).get('content') or '').strip() if choices else ''
            if text:
                return AIResponse(text=text, provider=self.name, model=model)
            return AIResponse(provider=self.name, model=model, error='openai:empty_response')
        return AIResponse(provider=self.name, model=model, error=f'openai:{err}')


class GeminiProvider(BaseAIProvider):
    name = 'gemini'
    label = 'Google Gemini (2.5 Flash)'
    env_var_names = ('GEMINI_API_KEY', 'GOOGLE_API_KEY')

    def _get_key(self) -> str:
        return (
            os.environ.get('GEMINI_API_KEY', '').strip()
            or os.environ.get('GOOGLE_API_KEY', '').strip()
        )

    def is_configured(self) -> bool:
        return bool(self._get_key())

    def generate(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        user_message: str,
    ) -> AIResponse:
        api_key = self._get_key()
        if not api_key:
            return AIResponse(provider=self.name, error='not_configured')

        explicit = os.environ.get('GEMINI_MODEL', '').strip()
        models = [m for m in [explicit, 'gemini-2.5-flash', 'gemini-2.5-flash-lite', 'gemini-2.0-flash'] if m]
        # Deduplicate preserving order
        models = list(dict.fromkeys(models))

        contents = [
            {
                'role': 'model' if m.get('role') == 'assistant' else 'user',
                'parts': [{'text': m.get('content', '')}],
            }
            for m in history[-8:]
        ]
        contents.append({'role': 'user', 'parts': [{'text': user_message}]})

        last_err = 'gemini:no_model_succeeded'
        for model in models:
            url = (
                f'https://generativelanguage.googleapis.com/v1beta/models/'
                f'{urllib.parse.quote(model, safe="")}:generateContent?key={urllib.parse.quote(api_key, safe="")}'
            )
            code, data, err = _http_json(
                url,
                payload={
                    'system_instruction': {'parts': [{'text': system_prompt}]},
                    'contents': contents,
                    'generationConfig': {'temperature': 0.35, 'maxOutputTokens': 360},
                },
            )
            if code == 200 and data:
                candidates = data.get('candidates') or []
                parts = candidates[0].get('content', {}).get('parts') or [] if candidates else []
                text = (parts[0].get('text') or '').strip() if parts else ''
                if text:
                    return AIResponse(text=text, provider=self.name, model=model)
                last_err = f'gemini({model}):empty_response'
            else:
                last_err = f'gemini({model}):{err}'
                if code in (401, 402, 403):
                    break

        return AIResponse(provider=self.name, error=last_err)


class KnowledgeBaseProvider(BaseAIProvider):
    """Built-in deterministic fallback grounded directly in live Django DB FAQs."""
    name = 'knowledge_base'
    label = 'Built-in Axoora Knowledge Base (Always On)'
    env_var_names = ()

    def is_configured(self) -> bool:
        return True

    def generate(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        user_message: str,
    ) -> AIResponse:
        from apps.chat.models import KnowledgeChunk
        from apps.content.models import FaqItem, ProductItem

        lower = user_message.lower().strip()

        stop_words = {
            'what', 'is', 'the', 'how', 'do', 'i', 'can', 'on', 'with', 'are', 'there', 'any',
            'for', 'my', 'to', 'a', 'an', 'and', 'or', 'in', 'of', 'explain', 'tell', 'about',
            'nigeria', 'nigerian', 'pidgin', 'english', 'axoora', 'please', 'much', 'does',
        }
        tokens = [
            w for w in ''.join(c if c.isalnum() else ' ' for c in lower).split()
            if len(w) > 2 and w not in stop_words
        ]

        # 1. Check live DB KnowledgeChunk / ProductItem / FaqItem first
        best_text: str | None = None
        best_score = 0

        for ch in KnowledgeChunk.objects.all():
            title_l = (ch.chunk_title or '').lower()
            kw_l = (ch.keywords or '').lower()
            body_l = (ch.content or '').lower()
            score = sum(
                3 if (t in title_l or t in kw_l) else (1 if t in body_l else 0)
                for t in tokens
            )
            if score > best_score:
                best_score = score
                best_text = ch.content

        for prod in ProductItem.objects.all():
            name_l = (prod.name or '').lower()
            desc_l = f"{prod.description or ''} {prod.highlight or ''} {prod.fee_structure or ''}".lower()
            score = sum(
                4 if t in name_l else (1 if t in desc_l else 0)
                for t in tokens
            )
            if score > best_score:
                best_score = score
                best_text = (
                    f"{prod.name}: {prod.description} "
                    f"({prod.fee_structure}). {prod.highlight}".strip()
                )

        for faq in FaqItem.objects.filter(is_active=True).order_by('order'):
            q_lower = faq.question.lower()
            haystack = f'{q_lower} {faq.answer.lower()}'
            score = sum(3 if t in q_lower else (1 if t in haystack else 0) for t in tokens)
            if score > best_score:
                best_score = score
                best_text = faq.answer

        if best_text and best_score >= 3:
            return AIResponse(text=best_text, provider=self.name, model='db-faq-matcher')

        if any(k in lower for k in ('tier', 'limit', 'kyc')):
            return AIResponse(
                text=(
                    'Limits are tier-based depending on your KYC level:\n'
                    '• Tier 1 (Basic): Daily limit of ₦50,000\n'
                    '• Tier 2 (Standard — BVN and NIN verified): Daily limit of ₦200,000\n'
                    '• Tier 3 (Full KYC — including address verification): Daily limit of ₦5,000,000\n'
                    'You can upgrade your tier in the app by submitting your government-issued ID, BVN, and proof of address.'
                ),
                provider=self.name,
                model='db-faq-matcher',
            )

        if any(k in lower for k in ('pos', 'aggregator', 'terminal')):
            return AIResponse(
                text=(
                    'Axoora POS & Aggregator Network is Coming Soon! It supports merchants, field agents, '
                    'and fleet aggregators — and turns daily POS transaction activity into verified data '
                    'that helps inform inventory financing, with a roadmap toward biometric/fingerprint payments.'
                ),
                provider=self.name,
                model='db-faq-matcher',
            )

        if any(k in lower for k in ('solar', 'hybrid', 'islamic', 'sharia', 'halal', 'riba', 'interest', 'equipment')):
            return AIResponse(
                text=(
                    'Axoora Business SME & Asset Financing (Coming Soon) covers inventory, business equipment, '
                    'solar panels, and hybrid energy systems. Every facility is structured through the appropriate '
                    'Sharia-compliant investment vehicle for the transaction, with strictly zero compound interest.'
                ),
                provider=self.name,
                model='db-faq-matcher',
            )

        if any(k in lower for k in ('lifestyle', 'flight', 'hotel', 'ride', 'event')):
            return AIResponse(
                text=(
                    'With Axoora Lifestyle, you can book flights, rides, event tickets, and hotels directly from '
                    'your wallet — with instant confirmation and clear refund tracking if a booking ever fails.'
                ),
                provider=self.name,
                model='db-faq-matcher',
            )

        return AIResponse(
            text=(
                'I can help with AXOORA AI accounts, Tier 1–3 limits, transfers & fees, savings & Pay Circles, '
                'bills, global eSIM, Axoora Lifestyle bookings, and our upcoming Business Financing (solar/equipment) '
                '& POS network. What would you like to know?'
            ),
            provider=self.name,
            model='db-faq-matcher',
        )
