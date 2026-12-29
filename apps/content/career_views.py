from typing import Any, cast

from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import CareerJob

DEFAULT_CAREER_JOBS = [
    {
        'title': 'Senior Mobile & Fullstack Engineer',
        'department': 'Core Platform',
        'location': 'Abuja (Cappador Mall) / Hybrid',
        'employment_type': 'Full-time',
        'description': (
            'Help build resilient payment handshakes and WhatsApp AI conversational banking tools. '
            'You should care deeply about offline resilience, low-latency NIP clearing, and clear, readable TypeScript.'
        ),
        'requirements': (
            '4+ years building production mobile or full-stack web apps\n'
            'Strong TypeScript, React/Next.js, or React Native / Flutter experience\n'
            'Experience with payment rails, idempotent APIs, or fintech systems is a strong plus'
        ),
        'apply_email': 'careers@axoora.ai',
        'apply_url': '',
        'is_active': True,
        'order': 1,
    },
    {
        'title': 'Agent Network Operations Specialist',
        'department': 'Agency Banking',
        'location': 'Abuja & Northern Commercial Corridors',
        'employment_type': 'Full-time',
        'description': (
            'Support field POS agents and aggregators. Responsible for rapid terminal deployment, '
            'dispute investigation within 60 seconds, and ensuring agents have liquidity float when their shops open.'
        ),
        'requirements': (
            'Experience in agency banking, POS distribution, or field merchant operations in Nigeria\n'
            'Strong communication and rapid issue resolution skills\n'
            'Comfortable working with aggregators and retail merchants on the ground'
        ),
        'apply_email': 'careers@axoora.ai',
        'apply_url': '',
        'is_active': True,
        'order': 2,
    },
    {
        'title': 'Customer Experience Lead (WhatsApp Banking Desk)',
        'department': 'Customer Support',
        'location': 'Abuja (Maitama)',
        'employment_type': 'Full-time',
        'description': (
            'Lead our high-touch banking support across WhatsApp and phone channels. '
            'Fluent in English, Pidgin, and Hausa or Yoruba. At Axoora, your problem has a name — you will never pass customers around.'
        ),
        'requirements': (
            '3+ years in fintech, banking, or high-trust customer operations\n'
            'Fluent in English and Nigerian Pidgin (Hausa, Yoruba, or Igbo is a strong plus)\n'
            'Calm, empathetic, and detail-oriented under pressure'
        ),
        'apply_email': 'careers@axoora.ai',
        'apply_url': '',
        'is_active': True,
        'order': 3,
    },
]


def ensure_default_career_jobs() -> None:
    if CareerJob.objects.count() == 0:
        for item in DEFAULT_CAREER_JOBS:
            CareerJob.objects.create(**item)


def _serialize_job(job: CareerJob) -> dict[str, Any]:
    return {
        'id': str(job.id),
        'title': job.title,
        'department': job.department,
        'location': job.location,
        'employment_type': job.employment_type,
        'description': job.description,
        'requirements': job.requirements,
        'apply_email': job.apply_email or 'careers@axoora.ai',
        'apply_url': job.apply_url or '',
        'is_active': job.is_active,
        'order': job.order,
        'created_at': job.created_at.isoformat() if job.created_at else None,
        'updated_at': job.updated_at.isoformat() if job.updated_at else None,
    }


class CareerJobListCreateView(APIView):
    """List job openings (public `?active=true` or admin all) and create new roles."""
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        ensure_default_career_jobs()
        active_param = (request.query_params.get('active') or '').strip().lower()
        department = (request.query_params.get('department') or '').strip().lower()
        search = (request.query_params.get('search') or '').strip().lower()

        qs = CareerJob.objects.all().order_by('order', '-created_at')
        if active_param == 'true':
            qs = qs.filter(is_active=True)
        elif active_param == 'false':
            qs = qs.filter(is_active=False)

        results = []
        for job in qs:
            if department and job.department.lower() != department:
                continue
            if search:
                haystack = f"{job.title} {job.department} {job.location} {job.employment_type} {job.description}".lower()
                if search not in haystack:
                    continue
            results.append(_serialize_job(job))

        return Response({'count': len(results), 'results': results})

    def post(self, request):
        req_data: dict[str, Any] = cast(dict[str, Any], request.data)
        title = str(req_data.get('title') or '').strip()[:180]
        description = str(req_data.get('description') or '').strip()

        if not title:
            return Response({'error': 'Job title is required.'}, status=status.HTTP_400_BAD_REQUEST)
        if not description:
            return Response({'error': 'Job description is required.'}, status=status.HTTP_400_BAD_REQUEST)

        job = CareerJob.objects.create(
            title=title,
            department=str(req_data.get('department') or 'Core Platform').strip()[:100] or 'Core Platform',
            location=str(req_data.get('location') or 'Abuja (Maitama) / Hybrid').strip()[:160] or 'Abuja (Maitama) / Hybrid',
            employment_type=str(req_data.get('employment_type') or 'Full-time').strip()[:60] or 'Full-time',
            description=description,
            requirements=str(req_data.get('requirements') or '').strip(),
            apply_email=str(req_data.get('apply_email') or 'careers@axoora.ai').strip() or 'careers@axoora.ai',
            apply_url=str(req_data.get('apply_url') or '').strip()[:500],
            is_active=bool(req_data.get('is_active', True)),
            order=int(req_data.get('order') or 0),
        )
        return Response({'success': True, 'data': _serialize_job(job)}, status=status.HTTP_201_CREATED)


class CareerJobDetailView(APIView):
    """Update or delete an existing job opening."""
    permission_classes = [permissions.AllowAny]

    def patch(self, request, job_id):
        job = CareerJob.get_by_id(job_id)
        if not job:
            return Response({'error': 'Job opening not found.'}, status=status.HTTP_404_NOT_FOUND)

        req_data: dict[str, Any] = cast(dict[str, Any], request.data)
        if 'title' in req_data:
            title = str(req_data['title'] or '').strip()[:180]
            if not title:
                return Response({'error': 'Job title cannot be empty.'}, status=status.HTTP_400_BAD_REQUEST)
            job.title = title
        if 'department' in req_data:
            job.department = str(req_data['department'] or 'Core Platform').strip()[:100]
        if 'location' in req_data:
            job.location = str(req_data['location'] or '').strip()[:160]
        if 'employment_type' in req_data:
            job.employment_type = str(req_data['employment_type'] or 'Full-time').strip()[:60]
        if 'description' in req_data:
            job.description = str(req_data['description'] or '').strip()
        if 'requirements' in req_data:
            job.requirements = str(req_data['requirements'] or '').strip()
        if 'apply_email' in req_data:
            job.apply_email = str(req_data['apply_email'] or 'careers@axoora.ai').strip()
        if 'apply_url' in req_data:
            job.apply_url = str(req_data['apply_url'] or '').strip()[:500]
        if 'is_active' in req_data:
            job.is_active = bool(req_data['is_active'])
        if 'order' in req_data:
            try:
                job.order = max(0, int(req_data['order']))
            except (TypeError, ValueError):
                pass

        job.save()
        return Response({'success': True, 'data': _serialize_job(job)})

    def delete(self, request, job_id):
        deleted = CareerJob.delete_by_id(job_id)
        if not deleted:
            return Response({'error': 'Job opening not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response({'success': True})
