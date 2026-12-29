import csv
import re
from typing import Any, cast

from django.http import HttpResponse
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import NewsletterSubscriber

EMAIL_RE = re.compile(r'^[^\s@]+@[^\s@]+\.[^\s@]+$')


def _serialize_subscriber(sub: NewsletterSubscriber) -> dict[str, Any]:
    return {
        'id': str(sub.id),
        'email': sub.email,
        'name': sub.name,
        'source': sub.source,
        'is_active': sub.is_active,
        'created_at': sub.created_at.isoformat() if sub.created_at else None,
        'updated_at': sub.updated_at.isoformat() if sub.updated_at else None,
    }


class NewsletterSubscribeView(APIView):
    """Public newsletter signup with graceful deduplication/reactivation."""
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        req_data: dict[str, Any] = cast(dict[str, Any], request.data)
        email = str(req_data.get('email') or '').strip().lower()
        name = str(req_data.get('name') or '').strip()
        source = str(req_data.get('source') or 'website_footer').strip()

        if not email or not EMAIL_RE.match(email):
            return Response(
                {'error': 'Please enter a valid email address.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        sub, created = NewsletterSubscriber.subscribe(email=email, name=name, source=source)
        try:
            from .email_service import send_trigger_email

            send_trigger_email(
                'newsletter_welcome',
                sub.email,
                {'full_name': sub.name or 'there', 'email': sub.email},
            )
        except Exception:
            pass
        return Response(
            {
                'success': True,
                'created': created,
                'message': 'You are subscribed to Axoora updates and insights.',
                'data': _serialize_subscriber(sub),
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class NewsletterSubscriberListView(APIView):
    """Admin list of newsletter subscribers with optional search & active filter."""
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        search = (request.query_params.get('search') or '').strip().lower()
        active_filter = (request.query_params.get('active') or '').strip().lower()

        qs = NewsletterSubscriber.objects.all().order_by('-created_at')
        if active_filter == 'true':
            qs = qs.filter(is_active=True)
        elif active_filter == 'false':
            qs = qs.filter(is_active=False)

        results = []
        for sub in qs:
            if search and search not in f"{sub.email} {sub.name} {sub.source}".lower():
                continue
            results.append(_serialize_subscriber(sub))

        return Response({'count': len(results), 'results': results})


class NewsletterSubscriberDetailView(APIView):
    """Admin toggle active status or remove a subscriber."""
    permission_classes = [permissions.AllowAny]

    def patch(self, request, sub_id):
        sub = NewsletterSubscriber.get_by_id(sub_id)
        if not sub:
            return Response({'error': 'Subscriber not found.'}, status=status.HTTP_404_NOT_FOUND)
        req_data: dict[str, Any] = cast(dict[str, Any], request.data)
        if 'is_active' in req_data:
            sub.is_active = bool(req_data['is_active'])
        if 'name' in req_data:
            sub.name = str(req_data['name']).strip()[:120]
        sub.save()
        return Response({'success': True, 'data': _serialize_subscriber(sub)})

    def delete(self, request, sub_id):
        deleted = NewsletterSubscriber.delete_by_id(sub_id)
        if not deleted:
            return Response({'error': 'Subscriber not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response({'success': True})


class NewsletterCsvExportView(APIView):
    """One-click CSV export of newsletter subscribers."""
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="axoora-newsletter-subscribers.csv"'

        writer = csv.writer(response)
        writer.writerow(['id', 'email', 'name', 'source', 'is_active', 'created_at'])
        for sub in NewsletterSubscriber.objects.all().order_by('-created_at'):
            writer.writerow([
                str(sub.id),
                sub.email,
                sub.name,
                sub.source,
                'true' if sub.is_active else 'false',
                sub.created_at.isoformat() if sub.created_at else '',
            ])
        return response


def _collect_audience_recipients(audience: str) -> list[dict[str, Any]]:
    from apps.waitlist.models import EarlyAccessWaitlist

    recipients: list[dict[str, Any]] = []
    if audience in ('newsletter', 'both'):
        for sub in NewsletterSubscriber.objects.filter(is_active=True):
            recipients.append({
                'email': sub.email,
                'full_name': sub.name or 'there',
                'products_of_interest': 'AXOORA Updates',
            })
    if audience in ('waitlist', 'both'):
        for lead in EarlyAccessWaitlist.objects.exclude(email='').exclude(email__isnull=True):
            recipients.append({
                'email': lead.email,
                'full_name': lead.full_name or 'there',
                'phone_e164': lead.phone_e164,
                'whatsapp_e164': lead.whatsapp_e164,
                'products_of_interest': lead.products_of_interest or ['AXOORA Banking Suite'],
            })
    return recipients


class NewsletterBroadcastView(APIView):
    """
    GET: Return live audience counts (active newsletter subscribers, waitlist emails, combined unique) + SMTP status.
    POST: Send a newsletter / launch broadcast email to the selected audience using a saved EmailTemplate or custom subject/body.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        from .email_service import is_smtp_configured

        newsletter_recs = _collect_audience_recipients('newsletter')
        waitlist_recs = _collect_audience_recipients('waitlist')
        unique_newsletter = {r['email'].strip().lower() for r in newsletter_recs if r.get('email')}
        unique_waitlist = {r['email'].strip().lower() for r in waitlist_recs if r.get('email')}
        unique_both = unique_newsletter | unique_waitlist

        return Response({
            'newsletter_active_count': len(unique_newsletter),
            'waitlist_email_count': len(unique_waitlist),
            'combined_unique_count': len(unique_both),
            'smtp_configured': is_smtp_configured(),
        })

    def post(self, request):
        from .email_service import is_smtp_configured, send_broadcast_emails
        from .models import EmailTemplate

        req_data: dict[str, Any] = cast(dict[str, Any], request.data)
        audience = str(req_data.get('audience') or 'newsletter').strip().lower()
        if audience not in ('newsletter', 'waitlist', 'both'):
            return Response(
                {'error': 'Audience must be newsletter, waitlist, or both.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        template_id = str(req_data.get('template_id') or '').strip()
        subject = str(req_data.get('subject') or '').strip()
        body = str(req_data.get('body') or '').strip()

        if template_id and (not subject or not body):
            tpl = EmailTemplate.get_by_id(template_id)
            if tpl:
                subject = subject or tpl.subject
                body = body or tpl.body

        if not subject or not body:
            return Response(
                {'error': 'Email subject and body are required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        recipients = _collect_audience_recipients(audience)
        sent_count = send_broadcast_emails(subject, body, recipients, async_send=True)
        if sent_count == 0:
            return Response(
                {'error': 'No active recipients with valid emails found for the selected audience.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        smtp_ready = is_smtp_configured()
        return Response({
            'success': True,
            'recipient_count': sent_count,
            'audience': audience,
            'smtp_configured': smtp_ready,
            'message': (
                f'Broadcast queued for {sent_count} recipient{"s" if sent_count != 1 else ""}.'
                if smtp_ready
                else f'Broadcast queued for {sent_count} recipient{"s" if sent_count != 1 else ""} (console mode — add SMTP credentials on server for live inbox delivery).'
            ),
        })
