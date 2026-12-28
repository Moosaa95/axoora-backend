import uuid
from typing import Any, cast

from django.utils.text import slugify
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .email_service import ensure_starter_templates, send_trigger_email
from .models import EmailTemplate

VALID_TRIGGERS = {c[0] for c in EmailTemplate.TRIGGER_CHOICES}


def _serialize_template(tpl: EmailTemplate) -> dict[str, Any]:
    return {
        'id': str(tpl.id),
        'name': tpl.name,
        'slug': tpl.slug,
        'trigger': tpl.trigger,
        'subject': tpl.subject,
        'body': tpl.body,
        'is_active': tpl.is_active,
        'is_default_for_trigger': tpl.is_default_for_trigger,
        'updated_at': tpl.updated_at.isoformat() if tpl.updated_at else None,
        'created_at': tpl.created_at.isoformat() if tpl.created_at else None,
    }


class EmailTemplateListCreateView(APIView):
    """List all email templates (auto-seeding starters) or create a new/blank template."""
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        ensure_starter_templates()
        templates = EmailTemplate.objects.all()
        return Response({
            'triggers': [{'value': k, 'label': v} for k, v in EmailTemplate.TRIGGER_CHOICES],
            'results': [_serialize_template(t) for t in templates],
        })

    def post(self, request):
        req_data: dict[str, Any] = cast(dict[str, Any], request.data)
        name = str(req_data.get('name') or '').strip()
        subject = str(req_data.get('subject') or '').strip()
        body = str(req_data.get('body') or '').strip()
        trigger = str(req_data.get('trigger') or 'custom').strip()
        is_active = bool(req_data.get('is_active', True))
        is_default = bool(req_data.get('is_default_for_trigger', False))

        if not name or not subject or not body:
            return Response(
                {'error': 'Template name, subject, and body are required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if trigger not in VALID_TRIGGERS:
            trigger = 'custom'

        base_slug = slugify(name)[:150] or 'email-template'
        slug = base_slug
        if EmailTemplate.objects.filter(slug=slug).exists():
            slug = f'{base_slug}-{str(uuid.uuid4())[:6]}'

        if is_default and trigger != 'custom':
            EmailTemplate.objects.filter(trigger=trigger, is_default_for_trigger=True).update(
                is_default_for_trigger=False
            )

        tpl = EmailTemplate.objects.create(
            name=name,
            slug=slug,
            trigger=trigger,
            subject=subject,
            body=body,
            is_active=is_active,
            is_default_for_trigger=is_default,
        )
        return Response({'success': True, 'data': _serialize_template(tpl)}, status=status.HTTP_201_CREATED)


class EmailTemplateDetailView(APIView):
    """Update, assign trigger default, or delete an email template."""
    permission_classes = [permissions.AllowAny]

    def patch(self, request, template_id):
        tpl = EmailTemplate.get_by_id(template_id)
        if not tpl:
            return Response({'error': 'Email template not found.'}, status=status.HTTP_404_NOT_FOUND)

        req_data: dict[str, Any] = cast(dict[str, Any], request.data)
        if 'name' in req_data:
            tpl.name = str(req_data['name']).strip()[:160]
        if 'subject' in req_data:
            tpl.subject = str(req_data['subject']).strip()[:255]
        if 'body' in req_data:
            tpl.body = str(req_data['body']).strip()
        if 'trigger' in req_data and req_data['trigger'] in VALID_TRIGGERS:
            tpl.trigger = req_data['trigger']
        if 'is_active' in req_data:
            tpl.is_active = bool(req_data['is_active'])
        if 'is_default_for_trigger' in req_data:
            tpl.is_default_for_trigger = bool(req_data['is_default_for_trigger'])
            if tpl.is_default_for_trigger and tpl.trigger != 'custom':
                EmailTemplate.objects.filter(
                    trigger=tpl.trigger, is_default_for_trigger=True
                ).exclude(id=tpl.id).update(is_default_for_trigger=False)

        tpl.save()
        return Response({'success': True, 'data': _serialize_template(tpl)})

    def delete(self, request, template_id):
        deleted = EmailTemplate.delete_by_id(template_id)
        if not deleted:
            return Response({'error': 'Email template not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response({'success': True})


class EmailTemplateTestSendView(APIView):
    """Send a live preview test email using a specific template."""
    permission_classes = [permissions.AllowAny]

    def post(self, request, template_id):
        tpl = EmailTemplate.get_by_id(template_id)
        if not tpl:
            return Response({'error': 'Email template not found.'}, status=status.HTTP_404_NOT_FOUND)
        req_data: dict[str, Any] = cast(dict[str, Any], request.data)
        to_email = str(req_data.get('to_email') or '').strip()
        if not to_email or '@' not in to_email:
            return Response({'error': 'Valid recipient email is required.'}, status=status.HTTP_400_BAD_REQUEST)

        send_trigger_email(
            tpl.trigger,
            to_email,
            {
                'full_name': 'Amina Abdullahi',
                'email': to_email,
                'phone_e164': '+2348012345678',
                'whatsapp_e164': '+2348012345678',
                'products_of_interest': ['Personal & Lifestyle Banking', 'Business Banking'],
            },
            template_override=tpl,
            async_send=True,
        )
        return Response({'success': True, 'message': f'Test email queued for {to_email}.'})
