from django.db.models import Avg, Count, Q
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.audit.models import AuditLog
from apps.audit.services import log_event
from apps.common.models import ApplicationSettings
from apps.common.permissions import IsAdministrator

from .models import AIRequestLog
from .netguard import EndpointNotAllowed
from .providers.base import ProviderError
from .serializers import (AIRequestLogSerializer, AnalyzeSerializer, ApplicationSettingsSerializer, AssistSerializer,
                          PredictSerializer, PublicSettingsSerializer)
from .service import AIError, AIService, build_llm


class AIThrottleMixin:
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai"


class AnalyzeView(AIThrottleMixin, APIView):
    def post(self, request):
        s = AnalyzeSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        data = s.validated_data
        service = AIService(request.user)
        doc_id = data.get("document_id")
        if data.get("blocks"):
            return Response({"results": service.analyze_blocks(data["blocks"], data.get("context", ""), document_id=doc_id)})
        return Response({"issues": service.analyze_text(data.get("text", ""), context=data.get("context", ""),
                                                        document_id=doc_id)})


class ProofreadView(AIThrottleMixin, APIView):
    """Grammarly-style proofreading of whole blocks with the local language model (second, slower pass)."""

    def post(self, request):
        s = AnalyzeSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        data = s.validated_data
        return Response({"results": AIService(request.user).proofread_blocks(data.get("blocks") or [],
                                                                             document_id=data.get("document_id"))})


class PredictView(AIThrottleMixin, APIView):
    def post(self, request):
        s = PredictSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        result = AIService(request.user).predict(d["before"], d["after"], d["context"], d["completion"], d["next_words"],
                                                 document_id=d.get("document_id"))
        return Response(result)


class AssistView(AIThrottleMixin, APIView):
    def post(self, request):
        s = AssistSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        try:
            result = AIService(request.user).assist(d["operation"], d["text"], d["options"], d["context"],
                                                    document_id=d.get("document_id"))
        except AIError as exc:
            code = status.HTTP_503_SERVICE_UNAVAILABLE if exc.code in {"provider_unavailable", "requires_llm"} else status.HTTP_400_BAD_REQUEST
            return Response({"detail": str(exc), "code": exc.code}, status=code)
        return Response(result)


class PublicConfigView(APIView):
    def get(self, request):
        return Response(PublicSettingsSerializer(ApplicationSettings.load()).data)


class StatusView(APIView):
    def get(self, request):
        return Response(AIService(request.user).status())


class SpeechStatusView(APIView):
    """Whether offline dictation is available, and with which engine."""

    def get(self, request):
        from . import speech

        return Response(speech.status())


class AdminSettingsView(APIView):
    permission_classes = [IsAdministrator]

    def get(self, request):
        return Response(ApplicationSettingsSerializer(ApplicationSettings.load()).data)

    def patch(self, request):
        from apps.common.models import ApplicationSettings as AS

        instance = AS.objects.get(singleton=1) if AS.objects.filter(singleton=1).exists() else AS.load()
        serializer = ApplicationSettingsSerializer(instance, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        obj = serializer.save(updated_by=request.user)
        changed = sorted(k for k in request.data.keys() if k != "ai_api_key")
        if "ai_api_key" in request.data:
            changed.append("ai_api_key (updated)")
        log_event(AuditLog.Action.SETTINGS_CHANGED, request=request, object_type="ApplicationSettings", object_id="1",
                  description="Application settings changed", fields=changed)
        return Response(ApplicationSettingsSerializer(obj).data)


class TestConnectionView(APIView):
    permission_classes = [IsAdministrator]

    def post(self, request):
        try:
            return Response(AIService(request.user).test_connection())
        except EndpointNotAllowed as exc:
            return Response({"ok": False, "results": {"llm": {"ok": False, "error": str(exc)}}})


class ModelListView(APIView):
    permission_classes = [IsAdministrator]

    def get(self, request):
        llm = build_llm(ApplicationSettings.load())
        if llm is None:
            return Response({"models": [], "detail": "No LLM provider configured."})
        try:
            return Response({"models": llm.list_models()})
        except (ProviderError, EndpointNotAllowed) as exc:
            return Response({"models": [], "detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


class AIRequestLogView(generics.ListAPIView):
    permission_classes = [IsAdministrator]
    serializer_class = AIRequestLogSerializer

    def get_queryset(self):
        qs = AIRequestLog.objects.select_related("user")
        p = self.request.query_params
        if p.get("type"):
            qs = qs.filter(request_type=p["type"])
        if p.get("user"):
            qs = qs.filter(user__username__iexact=p["user"])
        if p.get("success") in {"true", "false"}:
            qs = qs.filter(success=p["success"] == "true")
        return qs


class AIUsageStatsView(APIView):
    permission_classes = [IsAdministrator]

    def get(self, request):
        since = timezone.now() - timezone.timedelta(days=int(request.query_params.get("days", 7)))
        qs = AIRequestLog.objects.filter(created_at__gte=since)
        by_type = list(qs.values("request_type").annotate(count=Count("id"), avg_latency=Avg("latency_ms"),
                                                          failures=Count("id", filter=Q(success=False))))
        by_op = list(qs.filter(request_type="assist").values("operation").annotate(count=Count("id")).order_by("-count"))
        return Response({"since": since, "by_type": by_type, "by_operation": by_op, "total": qs.count()})
