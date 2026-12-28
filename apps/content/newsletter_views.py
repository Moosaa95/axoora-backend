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
