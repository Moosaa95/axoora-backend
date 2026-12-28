import csv
import json
import os
import re
import threading
import time
import urllib.request
from typing import Any, cast

from django.core.cache import cache
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.http import HttpResponse
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import APPROVED_EARLY_ACCESS_PRODUCTS, EarlyAccessWaitlist

NIGERIAN_MOBILE_PREFIXES = ('70', '80', '81', '90', '91')
E164_REGEX = re.compile(r'^\+[1-9]\d{7,14}$')
SIGNER = TimestampSigner(salt='axoora-waitlist-slide-v1')
RATE_LIMIT_MAX_PER_HOUR = 5
MIN_SUBMIT_ELAPSED_SECONDS = 2


def normalize_e164_phone(raw: str, default_country_code: str = '+234') -> tuple[str | None, str | None]:
    """
    Normalize local Nigerian inputs (080... -> +23480...) and enforce valid E.164
    + 10-digit Nigerian mobile prefixes (70, 80, 81, 90, 91).
    """
    cleaned = re.sub(r'[\s\-\(\)]+', '', (raw or '').strip())
    if not cleaned:
        return None, 'Phone number is required.'

    if cleaned.startswith('00'):
        cleaned = '+' + cleaned[2:]
    elif cleaned.startswith('0') and default_country_code == '+234':
        cleaned = '+234' + cleaned[1:]
    elif not cleaned.startswith('+'):
        if cleaned.startswith('234') and len(cleaned) == 13:
            cleaned = '+' + cleaned
        else:
            cleaned = default_country_code + cleaned

    if not E164_REGEX.match(cleaned):
        return None, 'Enter a valid international phone number (e.g., +2348012345678).'

    if cleaned.startswith('+234'):
        national = cleaned[4:]
        if len(national) != 10 or not national.startswith(NIGERIAN_MOBILE_PREFIXES):
            return None, 'Enter a valid 10-digit Nigerian mobile number starting with 70, 80, 81, 90, or 91.'

    return cleaned, None


def _fire_async_webhook(payload: dict[str, Any]) -> None:
    webhook_url = os.environ.get('WAITLIST_WEBHOOK_URL', '').strip()
    if not webhook_url:
        return

    def _send():
        try:
            req = urllib.request.Request(
                webhook_url,
                data=json.dumps(payload).encode('utf-8'),
                headers={
                    'Content-Type': 'application/json',
                    'User-Agent': 'AxooraWaitlistWebhook/1.2',
                },
                method='POST',
            )
            with urllib.request.urlopen(req, timeout=8):
                pass
        except Exception:
            pass

    threading.Thread(target=_send, daemon=True).start()


def _get_configured_waitlist_products() -> list[str]:
    """Read admin-configured Coming Soon waitlist products from HeroConfiguration, with safe defaults."""
    try:
        from apps.content.models import HeroConfiguration

        hero = HeroConfiguration.get_singleton()
        page_heroes = hero.page_heroes if isinstance(hero.page_heroes, dict) else {}
        site_settings = page_heroes.get('_site_settings') or {}
        configured = site_settings.get('waitlistProducts')
        if isinstance(configured, list):
            cleaned = [str(p).strip()[:100] for p in configured if str(p).strip()]
            if cleaned:
                return list(dict.fromkeys(cleaned))
    except Exception:
        pass
    return list(APPROVED_EARLY_ACCESS_PRODUCTS)


def _serialize_early_access(entry: EarlyAccessWaitlist) -> dict[str, Any]:
    return {
        'id': str(entry.id),
        'full_name': entry.full_name,
        'email': entry.email,
        'phone_e164': entry.phone_e164,
        'whatsapp_e164': entry.whatsapp_e164,
        'same_as_phone': entry.same_as_phone,
        'products_of_interest': entry.products_of_interest,
        'privacy_notice_version': entry.privacy_notice_version,
        'source_url': entry.source_url,
        'utm_params': entry.utm_params,
        'ip_address': entry.ip_address or '',
        'created_at': entry.created_at.isoformat() if entry.created_at else None,
        'updated_at': entry.updated_at.isoformat() if entry.updated_at else None,
    }


class EarlyAccessChallengeView(APIView):
    """Issues a server-signed anti-bot token for the Slide-to-Verify control."""
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        issued_ts = str(int(time.time()))
        token = SIGNER.sign(f'ok:{issued_ts}')
        return Response({'token': token, 'min_elapsed_seconds': MIN_SUBMIT_ELAPSED_SECONDS})


class EarlyAccessWaitlistView(APIView):
    """
    Spec V1.2 Waitlist & Early Access endpoint:
    - GET: Admin list of registrations with optional `?product=` & `?search=` filters.
    - POST: Public registration with strict E.164 validation, honeypot, >=2s timing check,
      server-signed slide token, IP rate limit (max 5/hr), graceful upsert on phone_e164,
      and optional async CRM webhook sync.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        product_filter = (request.query_params.get('product') or '').strip()
        search_query = (request.query_params.get('search') or '').strip().lower()

        qs = EarlyAccessWaitlist.objects.all().order_by('-created_at')
        results = []
        for entry in qs:
            products = entry.products_of_interest or []
            if product_filter and product_filter not in products:
                continue
            if search_query:
                haystack = f"{entry.full_name} {entry.phone_e164} {entry.whatsapp_e164} {' '.join(products)}".lower()
                if search_query not in haystack:
                    continue
            results.append(_serialize_early_access(entry))

        return Response({
            'count': len(results),
            'approved_products': _get_configured_waitlist_products(),
            'results': results,
        })

    def post(self, request):
        req_data: dict[str, Any] = cast(dict[str, Any], request.data)

        # 1. Hidden honeypot check
        honeypot = str(req_data.get('website') or req_data.get('hp_field') or '').strip()
        if honeypot:
            return Response(
                {
                    'success': True,
                    'message': "Registration confirmed. You will receive a priority notification via WhatsApp and SMS when AXOORA's latest release goes live.",
                },
                status=status.HTTP_200_OK,
            )

        # 2. IP rate limiting (max 5 registrations / hour per IP)
        x_forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
        ip_address = x_forwarded.split(',')[0].strip() if x_forwarded else (request.META.get('REMOTE_ADDR') or 'unknown')
        rate_key = f'axoora_early_access_rl:{ip_address}'
        current_count = int(cache.get(rate_key, 0) or 0)
        if current_count >= RATE_LIMIT_MAX_PER_HOUR:
            return Response(
                {'error': 'Too many registrations from this network. Please try again in an hour.'},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        # 3. Slide-to-Verify signed token + >=2s timing check
        slide_token = str(req_data.get('slide_token') or '').strip()
        slide_verified = bool(req_data.get('slide_verified', False))
        if not slide_verified:
            return Response(
                {'error': 'Please complete the "Slide to verify" bar before submitting.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if slide_token:
            try:
                unsigned = SIGNER.unsign(slide_token, max_age=3600)
                issued_ts = int(unsigned.split(':')[1])
                if (time.time() - issued_ts) < MIN_SUBMIT_ELAPSED_SECONDS:
                    return Response(
                        {'error': 'Please take a moment to review your details before submitting.'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            except (BadSignature, SignatureExpired, ValueError, IndexError):
                return Response(
                    {'error': 'Verification expired. Please refresh and slide to verify again.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # 4. Validate Full Name (trimmed, 2..120 chars)
        full_name = str(req_data.get('full_name') or '').strip()
        if len(full_name) < 2 or len(full_name) > 120:
            return Response(
                {'error': 'Full Name must be between 2 and 120 characters.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 5. Validate & normalize Phone Number (E.164)
        phone_e164, phone_err = normalize_e164_phone(str(req_data.get('phone_e164') or ''))
        if phone_err or not phone_e164:
            return Response({'error': phone_err or 'Invalid phone number.'}, status=status.HTTP_400_BAD_REQUEST)

        # 6. Validate WhatsApp Number
        same_as_phone = bool(req_data.get('same_as_phone', True))
        if same_as_phone:
            whatsapp_e164 = phone_e164
        else:
            whatsapp_e164, wa_err = normalize_e164_phone(str(req_data.get('whatsapp_e164') or ''))
            if wa_err or not whatsapp_e164:
                return Response(
                    {'error': f'WhatsApp number: {wa_err or "Invalid phone number."}'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # 7. Validate Products of Interest (>= 1 non-empty product, configurable by admin)
        raw_products = req_data.get('products_of_interest')
        if not isinstance(raw_products, list):
            return Response(
                {'error': 'Please select at least one product of interest.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        products = list(dict.fromkeys([
            str(p).strip()[:100]
            for p in raw_products
            if isinstance(p, str) and 2 <= len(str(p).strip()) <= 100
        ]))[:10]
        if not products:
            return Response(
                {'error': 'Please select at least one valid product of interest.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 8. Upsert registration (graceful deduplication on phone_e164)
        email = str(req_data.get('email') or '').strip().lower()
        privacy_version = str(req_data.get('privacy_notice_version') or '2026-12').strip()[:32]
        source_url = str(req_data.get('source_url') or '').strip()[:500]
        utm_params = req_data.get('utm_params') if isinstance(req_data.get('utm_params'), dict) else {}

        entry, created = EarlyAccessWaitlist.upsert_registration(
            full_name=full_name,
            email=email,
            phone_e164=phone_e164,
            whatsapp_e164=whatsapp_e164,
            same_as_phone=same_as_phone,
            products_of_interest=products,
            privacy_notice_version=privacy_version,
            source_url=source_url,
            utm_params=utm_params,
            ip_address=ip_address if ip_address != 'unknown' else None,
        )

        # Increment IP rate limit window (1 hour)
        cache.set(rate_key, current_count + 1, timeout=3600)

        serialized = _serialize_early_access(entry)
        _fire_async_webhook({'event': 'early_access_registered', 'created': created, 'data': serialized})

        # Automatically send the admin-configured 'waitlist_signup' EmailTemplate if email provided
        if entry.email:
            try:
                from apps.content.email_service import send_trigger_email

                send_trigger_email(
                    'waitlist_signup',
                    entry.email,
                    {
                        'full_name': entry.full_name,
                        'email': entry.email,
                        'phone_e164': entry.phone_e164,
                        'whatsapp_e164': entry.whatsapp_e164,
                        'products_of_interest': entry.products_of_interest,
                    },
                )
            except Exception:
                pass

        return Response(
            {
                'success': True,
                'created': created,
                'message': "Registration confirmed. You will receive a priority notification via WhatsApp and SMS when AXOORA's latest release goes live.",
                'data': serialized,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class EarlyAccessCsvExportView(APIView):
    """One-Click CSV Export including all schema columns for segmentation & launch messaging."""
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        product_filter = (request.query_params.get('product') or '').strip()
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="axoora-early-access-waitlist.csv"'

        writer = csv.writer(response)
        writer.writerow([
            'id',
            'full_name',
            'email',
            'phone_e164',
            'whatsapp_e164',
            'same_as_phone',
            'products_of_interest',
            'privacy_notice_version',
            'source_url',
            'utm_source',
            'utm_medium',
            'utm_campaign',
            'created_at',
            'updated_at',
        ])

        for entry in EarlyAccessWaitlist.objects.all().order_by('-created_at'):
            products = entry.products_of_interest or []
            if product_filter and product_filter not in products:
                continue
            utm = entry.utm_params or {}
            writer.writerow([
                str(entry.id),
                entry.full_name,
                entry.email,
                entry.phone_e164,
                entry.whatsapp_e164,
                'true' if entry.same_as_phone else 'false',
                ' | '.join(products),
                entry.privacy_notice_version,
                entry.source_url,
                utm.get('utm_source', ''),
                utm.get('utm_medium', ''),
                utm.get('utm_campaign', ''),
                entry.created_at.isoformat() if entry.created_at else '',
                entry.updated_at.isoformat() if entry.updated_at else '',
            ])

        return response
