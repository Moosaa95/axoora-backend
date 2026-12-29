import html
import logging
import threading
from typing import Any

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection

from .models import EmailTemplate

logger = logging.getLogger(__name__)

STARTER_EMAIL_TEMPLATES = [
    {
        'slug': 'waitlist-early-access-confirmation',
        'name': 'Waitlist Confirmation (Default)',
        'trigger': 'waitlist_signup',
        'subject': "You're on the AXOORA Early Access Waitlist!",
        'body': (
            "Hello {{full_name}},\n\n"
            "Registration confirmed! Thank you for joining the AXOORA Early Access Waitlist.\n\n"
            "Products you selected: {{products_of_interest}}\n"
            "Priority contact: {{whatsapp_e164}}\n\n"
            "You will receive a priority notification via WhatsApp, SMS, and email as soon as AXOORA's next-generation banking suite goes live.\n\n"
            "Want to try AXOORA today? Download our live MVP on the Apple App Store or Google Play.\n\n"
            "Warm regards,\n"
            "The AXOORA Team\n"
            "Support@axoora.ai · +234 813 807 6729"
        ),
        'is_active': True,
        'is_default_for_trigger': True,
    },
    {
        'slug': 'newsletter-welcome-default',
        'name': 'Newsletter Welcome (Default)',
        'trigger': 'newsletter_welcome',
        'subject': 'Welcome to the AXOORA Newsletter',
        'body': (
            "Hello {{full_name}},\n\n"
            "Welcome to the AXOORA Newsletter! You'll now receive our latest product releases, "
            "Sharia-compliant business finance insights, and everyday money updates straight to your inbox.\n\n"
            "Protected under the Nigeria Data Protection Act (NDPA). You can opt out at any time.\n\n"
            "Warm regards,\n"
            "AXOORA Financial Technologies Limited\n"
            "https://axoora.ai"
        ),
        'is_active': True,
        'is_default_for_trigger': True,
    },
    {
        'slug': 'product-launch-announcement',
        'name': 'Product Launch Announcement',
        'trigger': 'launch_announcement',
        'subject': 'AXOORA Next-Generation Banking Suite is Live!',
        'body': (
            "Hello {{full_name}},\n\n"
            "The wait is over — AXOORA's latest release is officially live!\n\n"
            "As a priority early-access member interested in {{products_of_interest}}, you can now get started directly in the AXOORA app.\n\n"
            "Download on Apple App Store or Google Play today.\n\n"
            "Warm regards,\n"
            "The AXOORA Team"
        ),
        'is_active': True,
        'is_default_for_trigger': True,
    },
]


def ensure_starter_templates() -> None:
    if EmailTemplate.objects.exists():
        return
    for item in STARTER_EMAIL_TEMPLATES:
        EmailTemplate.objects.get_or_create(slug=item['slug'], defaults=item)


def render_template_text(raw: str, context: dict[str, Any]) -> str:
    rendered = raw or ''
    for key, val in context.items():
        if isinstance(val, list):
            replacement = ', '.join(str(v) for v in val)
        else:
            replacement = str(val or '')
        rendered = rendered.replace(f'{{{{{key}}}}}', replacement)
    return rendered


def _wrap_branded_html(subject: str, body_text: str) -> str:
    safe_subject = html.escape(subject)
    paragraphs = ''.join(
        f'<p style="margin:0 0 14px;color:#334155;font-size:15px;line-height:1.65;">{html.escape(p).replace(chr(10), "<br/>")}</p>'
        for p in body_text.split('\n\n')
        if p.strip()
    )
    return f"""<!DOCTYPE html>
<html>
<body style="margin:0;padding:24px;background:#f7f9fb;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
  <div style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #dde3ea;border-radius:20px;overflow:hidden;">
    <div style="background:#043e97;padding:24px 28px;color:#ffffff;">
      <div style="font-size:18px;font-weight:800;letter-spacing:-0.02em;">AXOORA</div>
      <div style="font-size:13px;color:#d6ebff;margin-top:4px;">{safe_subject}</div>
    </div>
    <div style="padding:28px;">
      {paragraphs}
    </div>
    <div style="padding:16px 28px;background:#f7f9fb;border-top:1px solid #edf1f7;font-size:11.5px;color:#6c7a89;">
      AXOORA Financial Technologies Limited · Suite 08, Block C, Cappador Mall, 85 Aguiyi Ironsi Street, Maitama, Abuja<br/>
      Banking via CBN-licensed, NDIC-insured Rubies MFB · NDPC Compliant
    </div>
  </div>
</body>
</html>"""


def send_trigger_email(
    trigger: str,
    to_email: str,
    context: dict[str, Any] | None = None,
    *,
    template_override: EmailTemplate | None = None,
    async_send: bool = True,
) -> bool:
    """
    Find the active EmailTemplate assigned to `trigger`, render placeholders,
    and send via Django's configured email backend without blocking HTTP requests.
    """
    clean_to = (to_email or '').strip()
    if not clean_to or '@' not in clean_to:
        return False

    ensure_starter_templates()
    tpl = template_override or (
        EmailTemplate.objects.filter(trigger=trigger, is_active=True, is_default_for_trigger=True).first()
        or EmailTemplate.objects.filter(trigger=trigger, is_active=True).first()
    )
    if not tpl:
        return False

    ctx = {
        'full_name': 'there',
        'email': clean_to,
        'phone_e164': '',
        'whatsapp_e164': '',
        'products_of_interest': 'AXOORA Banking Suite',
        **(context or {}),
    }
    subject = render_template_text(tpl.subject, ctx)
    text_body = render_template_text(tpl.body, ctx)
    html_body = _wrap_branded_html(subject, text_body)
    from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', None) or 'AXOORA <support@axoora.ai>'

    def _dispatch():
        try:
            msg = EmailMultiAlternatives(
                subject=subject,
                body=text_body,
                from_email=from_email,
                to=[clean_to],
            )
            msg.attach_alternative(html_body, 'text/html')
            msg.send(fail_silently=True)
        except Exception as exc:
            logger.debug('Trigger email (%s) failed silently: %s', trigger, exc)

    if async_send:
        threading.Thread(target=_dispatch, daemon=True).start()
    else:
        _dispatch()
    return True


def is_smtp_configured() -> bool:
    return bool(str(getattr(settings, 'EMAIL_HOST', '') or '').strip())


def send_broadcast_emails(
    subject_tpl: str,
    body_tpl: str,
    recipients: list[dict[str, Any]],
    *,
    async_send: bool = True,
) -> int:
    """
    Send a personalized branded broadcast email to a deduplicated list of recipients.
    Each recipient dict supports: email, full_name, phone_e164, whatsapp_e164, products_of_interest.
    Reuses a single SMTP connection in a background thread.
    """
    seen: set[str] = set()
    cleaned_recipients: list[dict[str, Any]] = []
    for rec in recipients:
        em = str(rec.get('email') or '').strip().lower()
        if not em or '@' not in em or em in seen:
            continue
        seen.add(em)
        cleaned_recipients.append({**rec, 'email': em})

    if not cleaned_recipients:
        return 0

    from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', None) or 'AXOORA <support@axoora.ai>'

    def _dispatch_batch():
        try:
            connection = get_connection(fail_silently=True)
            messages: list[EmailMultiAlternatives] = []
            for rec in cleaned_recipients:
                ctx = {
                    'full_name': rec.get('full_name') or 'there',
                    'email': rec['email'],
                    'phone_e164': rec.get('phone_e164') or '',
                    'whatsapp_e164': rec.get('whatsapp_e164') or '',
                    'products_of_interest': rec.get('products_of_interest') or 'AXOORA Banking Suite',
                }
                rendered_subject = render_template_text(subject_tpl, ctx)
                rendered_body = render_template_text(body_tpl, ctx)
                html_body = _wrap_branded_html(rendered_subject, rendered_body)

                msg = EmailMultiAlternatives(
                    subject=rendered_subject,
                    body=rendered_body,
                    from_email=from_email,
                    to=[rec['email']],
                    connection=connection,
                )
                msg.attach_alternative(html_body, 'text/html')
                messages.append(msg)

            connection.open()
            connection.send_messages(messages)
            connection.close()
        except Exception as exc:
            logger.debug('Broadcast email batch failed silently: %s', exc)

    if async_send:
        threading.Thread(target=_dispatch_batch, daemon=True).start()
    else:
        _dispatch_batch()
    return len(cleaned_recipients)
