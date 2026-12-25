from typing import Any, cast
from django.utils import timezone
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import permissions, status
from ..common.pagination import paginate_queryset
from .models import ChatSession, ChatMessage, AIProviderConfig, KnowledgeDocument
from .enums import ChatStatus, MessageSender, KnowledgeCategory
from .ai_engine import AIEngineRouter, PROVIDER_REGISTRY
from .ai_engine.router import index_knowledge_document
from .serializers import (
    ChatMessageSerializer,
    ChatSessionSerializer,
    ChatSendMessageInputSerializer,
    ChatEscalateInputSerializer,
    ChatAgentReplyInputSerializer,
)
from .services import generate_ai_response, get_whatsapp_escalation_url
from .rag import retrieve_relevant_chunks, generate_rag_answer


class ChatSendMessageView(APIView):
    """
    Public endpoint for live chat:
    Receives customer questions, generates AI domain answers, or triggers human escalation.
    Uses model classmethods on ChatSession and ChatMessage.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        serializer = ChatSendMessageInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data: dict[str, Any] = cast(dict[str, Any], serializer.validated_data)

        x_forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
        ip_address = x_forwarded.split(',')[0].strip() if x_forwarded else request.META.get('REMOTE_ADDR')
        user_agent = request.META.get('HTTP_USER_AGENT', '')

        # 1. Retrieve or create session via model classmethod
        session = ChatSession.get_or_create_session(
            session_id=data.get('session_id'),
            customer_name=data.get('customer_name', ''),
            customer_phone=data.get('customer_phone', ''),
            ip_address=ip_address,
            user_agent=user_agent,
        )

        # 2. Record Customer Message via model classmethod
        ChatMessage.create_message(
            session=session,
            sender=MessageSender.USER,
            text=data['text'],
        )

        # 3. Check if human agent is currently handling this session
        if session.status == ChatStatus.HUMAN_ACTIVE:
            ai_reply_text = (
                "Your conversation is currently connected to an Axoora live support agent. "
                "An officer is reviewing your latest message and will reply in this chat momentarily."
            )
            reply_msg = ChatMessage.create_message(
                session=session,
                sender=MessageSender.SYSTEM,
                text=ai_reply_text,
                suggested_actions=[
                    {"label": "WhatsApp Desk Instead", "action": "open_url", "url": get_whatsapp_escalation_url(session, data['text']), "primary": True},
                    {"label": "Continue with AI Assistant", "action": "continue_ai"},
                ],
            )
            return Response({
                "session_id": str(session.session_id),
                "ticket_code": session.ticket_code,
                "status": session.status,
                "reply": ChatMessageSerializer(reply_msg).data,
            })

        # 4. Generate AI response via pluggable AI engine (or human escalation)
        ai_out = generate_ai_response(session, data['text'])
        if len(ai_out) == 6:
            reply_text, suggested_actions, is_escalation, provider_name, model_name, fallback_errors = ai_out
        else:
            reply_text, suggested_actions, is_escalation = ai_out
            provider_name, model_name, fallback_errors = 'escalation', '', []

        reply_msg = ChatMessage.create_message(
            session=session,
            sender=MessageSender.AI,
            text=reply_text,
            suggested_actions=suggested_actions,
            is_escalation_trigger=is_escalation,
        )

        return Response({
            "session_id": str(session.session_id),
            "ticket_code": session.ticket_code,
            "status": session.status,
            "provider": provider_name,
            "model": model_name,
            "fallback_reason": " | ".join(fallback_errors) if fallback_errors else None,
            "reply": ChatMessageSerializer(reply_msg).data,
        })


class ChatEscalateView(APIView):
    """
    Explicit endpoint for customer to submit contact info for priority human escalation.
    Uses model classmethods ChatSession.escalate_session() and ChatMessage.create_message().
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        serializer = ChatEscalateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data: dict[str, Any] = cast(dict[str, Any], serializer.validated_data)

        session = ChatSession.escalate_session(
            session_id=data['session_id'],
            customer_name=data['customer_name'],
            customer_phone=data['customer_phone'],
            customer_email=data.get('customer_email', ''),
            reason=data.get('reason', ''),
        )
        if not session:
            return Response({"error": "Session not found."}, status=status.HTTP_404_NOT_FOUND)

        wa_url = get_whatsapp_escalation_url(session, data.get('reason', 'Human support escalation'))

        # Add system confirmation message to transcript
        system_msg = ChatMessage.create_message(
            session=session,
            sender=MessageSender.SYSTEM,
            text=(
                f"Priority ticket #{session.ticket_code} created for {session.customer_name}. "
                f"A dedicated customer agent from our Maitama desk has been dispatched to assist you on WhatsApp ({session.customer_phone}) "
                f"or continue here."
            ),
            suggested_actions=[
                {"label": "💬 Open WhatsApp With Officer Now", "action": "open_url", "url": wa_url, "primary": True},
            ],
            is_escalation_trigger=True,
        )

        return Response({
            "success": True,
            "session_id": str(session.session_id),
            "ticket_code": session.ticket_code,
            "whatsapp_url": wa_url,
            "status": session.status,
            "message": "Human agent escalation successfully initiated.",
            "transcript_message": ChatMessageSerializer(system_msg).data,
        })


class ChatSessionHistoryView(APIView):
    """
    Retrieve full transcript of a chat session.
    Uses model classmethod ChatSession.get_by_session_id().
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request, session_id):
        session = ChatSession.get_by_session_id(session_id)
        if not session:
            return Response({"error": "Session not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(ChatSessionSerializer(session).data)


def get_user_actual_name(user, fallback_name=''):
    """Resolve the genuine name of the authenticated user to prevent identity spoofing."""
    if user and getattr(user, 'is_authenticated', False):
        try:
            from apps.team.models import TeamMember
            profile = TeamMember.objects.filter(user=user).first()
            if profile and profile.full_name:
                return profile.full_name
        except Exception:
            pass
        name = user.get_full_name()
        if name:
            return name
        if getattr(user, 'username', ''):
            return user.username
    return fallback_name or 'Support Officer'


class ChatAgentReplyView(APIView):
    """
    Staff / Agent endpoint to reply directly to a customer in the chat session.
    Guarantees the actual name of the responding officer is permanently recorded.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        serializer = ChatAgentReplyInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data: dict[str, Any] = cast(dict[str, Any], serializer.validated_data)

        session = ChatSession.get_by_session_id(data['session_id'])
        if not session:
            return Response({"error": "Session not found."}, status=status.HTTP_404_NOT_FOUND)

        session.status = ChatStatus.HUMAN_ACTIVE
        agent_name = get_user_actual_name(request.user, fallback_name=str(data.get('agent_name') or '').strip())

        if request.user and request.user.is_authenticated and not session.assigned_agent:
            session.assigned_agent = request.user
            session.save(update_fields=['status', 'assigned_agent', 'updated_at'])
        else:
            session.save(update_fields=['status', 'updated_at'])

        msg = ChatMessage.create_message(
            session=session,
            sender=MessageSender.AGENT,
            sender_name=agent_name,
            text=f"[{agent_name}]: {data['text']}",
        )

        return Response({
            "success": True,
            "status": session.status,
            "message": ChatMessageSerializer(msg).data,
        })


class ChatInactivityView(APIView):
    """
    Handles customer inactivity warning and auto-disconnect when speaking with a human agent.
    - 'warn': Records a warning notice in the transcript indicating chat will disconnect soon if no response.
    - 'disconnect': Disconnects the session due to inactivity, updates status to CLOSED, and appends a disconnect notice.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        session_id = request.data.get('session_id')
        action = request.data.get('action')  # 'warn' or 'disconnect'
        if not session_id or not action:
            return Response(
                {"error": "session_id and action ('warn' or 'disconnect') are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        session = ChatSession.get_by_session_id(session_id)
        if not session:
            return Response({"error": "Session not found."}, status=status.HTTP_404_NOT_FOUND)

        if action == 'warn':
            msg_text = (
                "⚠️ Inactivity Warning: Are you still there? "
                "Our agent is waiting for your reply. This chat will automatically disconnect in 60 seconds if we don't hear from you."
            )
            msg = ChatMessage.create_message(
                session=session,
                sender=MessageSender.SYSTEM,
                text=msg_text,
                suggested_actions=[
                    {"label": "✅ I'm Still Here", "action": "quick_reply", "text": "Yes, I am still here!"},
                    {"label": "💬 Switch to WhatsApp", "action": "open_url", "url": get_whatsapp_escalation_url(session, "Continuing inactive chat on WhatsApp")},
                ],
            )
            return Response({
                "success": True,
                "action": "warn",
                "status": session.status,
                "message": ChatMessageSerializer(msg).data,
            })

        elif action == 'disconnect':
            session.status = ChatStatus.CLOSED
            session.resolved_at = timezone.now()
            session.save(update_fields=['status', 'resolved_at', 'updated_at'])

            msg_text = (
                f"⚠️ Chat session disconnected due to customer inactivity. "
                f"Ticket #{session.ticket_code} has been closed. "
                f"You can start a new chat anytime or message our Maitama support desk directly on WhatsApp."
            )
            msg = ChatMessage.create_message(
                session=session,
                sender=MessageSender.SYSTEM,
                text=msg_text,
                suggested_actions=[
                    {"label": "💬 Message WhatsApp Desk", "action": "open_url", "url": get_whatsapp_escalation_url(session, "Reopening disconnected ticket")},
                ],
            )
            return Response({
                "success": True,
                "action": "disconnect",
                "status": session.status,
                "message": ChatMessageSerializer(msg).data,
            })

        return Response({"error": f"Invalid action: '{action}'"}, status=status.HTTP_400_BAD_REQUEST)


class ChatSessionListView(APIView):
    """
    Staff/Admin endpoint to view, search, and paginate all active customer chat sessions and raised tickets.
    Uses model classmethod ChatSession.get_all_sessions().
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        status_filter = request.query_params.get('status')
        search_filter = request.query_params.get('search')
        priority_filter = request.query_params.get('priority')
        queryset = ChatSession.get_all_sessions(
            status=status_filter,
            search=search_filter,
            priority=priority_filter,
        )

        paginator, page = paginate_queryset(queryset, request, page_size=50)
        serializer = ChatSessionSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class ChatSessionDetailView(APIView):
    """
    Update session status (resolve, return to AI, close), assign officer, add resolution notes, or delete.
    Guarantees that ticket resolution permanently identifies the actual officer who resolved it.
    """
    permission_classes = [permissions.AllowAny]

    def patch(self, request, session_id):
        data: dict[str, Any] = cast(dict[str, Any], dict(request.data))
        new_status = data.get('status')

        if new_status == ChatStatus.RESOLVED:
            resolving_name = get_user_actual_name(
                request.user,
                fallback_name=str(data.get('resolved_by_name') or '').strip()
            )
            data['resolved_by_name'] = resolving_name
            if request.user and request.user.is_authenticated:
                data['resolved_by'] = request.user
            if not data.get('resolved_at'):
                data['resolved_at'] = timezone.now()

        updated = ChatSession.update_session(session_id, **data)
        if not updated:
            return Response({"error": "Session not found."}, status=status.HTTP_404_NOT_FOUND)

        if new_status == ChatStatus.RESOLVED:
            officer_name = updated.resolved_by_name or 'our support desk'
            notes = f" Resolution Note: {updated.resolution_notes}" if updated.resolution_notes else ""
            ChatMessage.create_message(
                session=updated,
                sender=MessageSender.SYSTEM,
                sender_name=officer_name,
                text=f"Ticket #{updated.ticket_code} has been resolved by {officer_name}.{notes} Reply anytime to reopen.",
            )
        elif new_status == ChatStatus.AI_ACTIVE:
            ChatMessage.create_message(
                session=updated,
                sender=MessageSender.SYSTEM,
                sender_name="System",
                text="Switched back to Axoora AI Concierge. Ask any question below!",
            )

        refreshed = ChatSession.get_by_session_id(session_id) or updated
        return Response({
            "success": True,
            "data": ChatSessionSerializer(refreshed).data,
        })

    def delete(self, request, session_id):
        deleted = ChatSession.delete_by_id(session_id)
        if not deleted:
            return Response({"error": "Session not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"success": True, "message": "Chat session deleted."})


class RagQueryView(APIView):
    """
    RAG Explorer Endpoint:
    Directly query the RAG retriever and grounded generation pipeline.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        req_data: dict[str, Any] = cast(dict[str, Any], request.data)
        query = str(req_data.get('query', '')).strip()
        top_k = int(req_data.get('top_k', 3))
        if not query:
            return Response({"error": "A query string is required."}, status=status.HTTP_400_BAD_REQUEST)

        chunks = retrieve_relevant_chunks(query, top_k=top_k)
        answer, sources, suggested_actions = generate_rag_answer(query, chunks)

        return Response({
            "query": query,
            "answer": answer,
            "sources": sources,
            "retrieved_chunks": chunks,
            "suggested_actions": suggested_actions,
        })


class ChatAIProviderConfigView(APIView):
    """
    Staff/Admin control plane for the pluggable AI engine.
    - GET: inspect active mode ('auto' | 'pinned'), active provider, fallback order, and provider health.
    - PATCH: switch mode, pin a specific provider, or reorder fallback priority in 1 click.
    """
    permission_classes = [permissions.AllowAny]

    def _serialize(self, config: AIProviderConfig) -> dict[str, Any]:
        providers = []
        status_map = config.provider_status or {}
        for info in AIEngineRouter.list_providers():
            p_status = status_map.get(info['name'], {})
            providers.append({
                **info,
                'health': p_status.get('status', 'ready' if info['configured'] else 'unconfigured'),
                'last_model': p_status.get('model', ''),
                'last_error': p_status.get('last_error', ''),
                'last_success_at': p_status.get('last_success_at'),
                'last_error_at': p_status.get('last_error_at'),
            })
        return {
            'mode': config.mode,
            'active_provider': config.active_provider,
            'fallback_order': config.fallback_order,
            'last_used_provider': config.last_used_provider,
            'last_used_model': config.last_used_model,
            'providers': providers,
        }

    def get(self, request):
        config = AIProviderConfig.get_config()
        return Response(self._serialize(config))

    def patch(self, request):
        config = AIProviderConfig.get_config()
        req_data: dict[str, Any] = cast(dict[str, Any], request.data)
        valid_providers = set(PROVIDER_REGISTRY.keys())

        mode = req_data.get('mode')
        if mode in ('auto', 'pinned'):
            config.mode = mode

        active_provider = req_data.get('active_provider')
        if active_provider in valid_providers:
            config.active_provider = active_provider

        fallback_order = req_data.get('fallback_order')
        if isinstance(fallback_order, list):
            cleaned = [p for p in fallback_order if p in valid_providers]
            if cleaned:
                config.fallback_order = cleaned

        config.save()
        return Response({'success': True, 'data': self._serialize(config)})


class ChatKnowledgeDocumentListCreateView(APIView):
    """List or create AI Knowledge Base playbooks / SOPs (auto-indexed for RAG)."""
    permission_classes = [permissions.AllowAny]

    def _serialize(self, doc: KnowledgeDocument) -> dict[str, Any]:
        return {
            'id': str(doc.id),
            'title': doc.title,
            'slug': doc.slug,
            'category': doc.category,
            'content': doc.content,
            'source_url': doc.source_url,
            'is_active': doc.is_active,
            'chunks_count': doc.chunks.count(),
            'updated_at': doc.updated_at.isoformat() if doc.updated_at else None,
        }

    def get(self, request):
        docs = KnowledgeDocument.objects.all().order_by('-updated_at')
        return Response({'results': [self._serialize(d) for d in docs]})

    def post(self, request):
        from django.utils.text import slugify
        import uuid

        req_data: dict[str, Any] = cast(dict[str, Any], request.data)
        title = str(req_data.get('title', '')).strip()
        content = str(req_data.get('content', '')).strip()
        category = str(req_data.get('category', KnowledgeCategory.GENERAL)).strip() or KnowledgeCategory.GENERAL

        if not title or not content:
            return Response({'error': 'Title and content are required.'}, status=status.HTTP_400_BAD_REQUEST)

        valid_cats = {c[0] for c in KnowledgeCategory.choices}
        if category not in valid_cats:
            category = KnowledgeCategory.GENERAL

        base_slug = slugify(title)[:220] or 'axoora-doc'
        slug = base_slug
        if KnowledgeDocument.objects.filter(slug=slug).exists():
            slug = f"{base_slug}-{str(uuid.uuid4())[:6]}"

        doc = KnowledgeDocument.objects.create(
            title=title,
            slug=slug,
            category=category,
            content=content,
            source_url=str(req_data.get('source_url', '')).strip(),
            is_active=True,
        )
        index_knowledge_document(doc)
        return Response({'success': True, 'data': self._serialize(doc)}, status=status.HTTP_201_CREATED)


class ChatKnowledgeDocumentDetailView(APIView):
    """Update, toggle, or delete an AI Knowledge Base document."""
    permission_classes = [permissions.AllowAny]

    def patch(self, request, doc_id):
        doc = KnowledgeDocument.get_by_id(doc_id)
        if not doc:
            return Response({'error': 'Knowledge document not found.'}, status=status.HTTP_404_NOT_FOUND)
        req_data: dict[str, Any] = cast(dict[str, Any], request.data)
        for field in ('title', 'content', 'category', 'source_url', 'is_active'):
            if field in req_data:
                setattr(doc, field, req_data[field])
        doc.save()
        index_knowledge_document(doc)
        return Response({
            'success': True,
            'data': {
                'id': str(doc.id),
                'title': doc.title,
                'slug': doc.slug,
                'category': doc.category,
                'content': doc.content,
                'is_active': doc.is_active,
                'chunks_count': doc.chunks.count(),
                'updated_at': doc.updated_at.isoformat() if doc.updated_at else None,
            },
        })

    def delete(self, request, doc_id):
        deleted = KnowledgeDocument.delete_by_id(doc_id)
        if not deleted:
            return Response({'error': 'Knowledge document not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response({'success': True})


class ChatTeachAIView(APIView):
    """
    1-Click 'Teach AI This Answer': saves a verified Q&A into the live
    Knowledge Base (and indexes it immediately for RAG) so Axoora AI answers
    it accurately on the very next chat.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        from django.utils.text import slugify
        import uuid

        req_data: dict[str, Any] = cast(dict[str, Any], request.data)
        question = str(req_data.get('question', '')).strip()
        answer = str(req_data.get('answer', '')).strip()
        category = str(req_data.get('category', KnowledgeCategory.GENERAL)).strip() or KnowledgeCategory.GENERAL

        if not question or not answer:
            return Response({'error': 'Question and answer are required.'}, status=status.HTTP_400_BAD_REQUEST)

        valid_cats = {c[0] for c in KnowledgeCategory.choices}
        if category not in valid_cats:
            category = KnowledgeCategory.GENERAL

        base_slug = slugify(f"taught-{question}")[:220] or f"taught-{str(uuid.uuid4())[:6]}"
        slug = base_slug
        if KnowledgeDocument.objects.filter(slug=slug).exists():
            slug = f"{base_slug}-{str(uuid.uuid4())[:6]}"

        doc = KnowledgeDocument.objects.create(
            title=question[:250],
            slug=slug,
            category=category,
            content=f"Customer Question: {question}\n\nVerified Axoora Answer: {answer}",
            is_active=True,
        )
        chunks = index_knowledge_document(doc)
        return Response(
            {
                'success': True,
                'data': {
                    'id': str(doc.id),
                    'title': doc.title,
                    'chunks_count': chunks,
                },
            },
            status=status.HTTP_201_CREATED,
        )


class ChatMessageFeedbackView(APIView):
    """
    POST: Record thumbs-up ('up') or thumbs-down ('down') on an AI message.
    GET: Return recent thumbs-down AI messages + the user question that triggered them ('Needs Training' queue).
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        bad_msgs = (
            ChatMessage.objects.select_related('session')
            .filter(feedback='down')
            .order_by('-updated_at')[:25]
        )
        items = []
        for msg in bad_msgs:
            # Find the preceding customer question in this session
            prev_user = (
                ChatMessage.objects.filter(
                    session=msg.session,
                    sender=MessageSender.USER,
                    created_at__lte=msg.created_at,
                )
                .order_by('-created_at')
                .first()
            )
            items.append({
                'id': str(msg.id),
                'session_id': str(msg.session_id),
                'ticket_code': msg.session.ticket_code,
                'question': prev_user.text if prev_user else msg.session.issue_summary or 'Customer inquiry',
                'ai_reply': msg.text,
                'created_at': msg.created_at.isoformat() if msg.created_at else None,
            })
        return Response({'results': items})

    def post(self, request):
        req_data: dict[str, Any] = cast(dict[str, Any], request.data)
        msg_id = req_data.get('message_id')
        rating = str(req_data.get('feedback', '')).strip().lower()
        if not msg_id or rating not in ('up', 'down'):
            return Response({'error': 'message_id and feedback (up|down) are required.'}, status=status.HTTP_400_BAD_REQUEST)

        msg = ChatMessage.get_by_id(msg_id)
        if not msg:
            return Response({'error': 'Message not found.'}, status=status.HTTP_404_NOT_FOUND)
        msg.feedback = rating
        msg.save(update_fields=['feedback', 'updated_at'])
        return Response({'success': True, 'message_id': str(msg.id), 'feedback': msg.feedback})
