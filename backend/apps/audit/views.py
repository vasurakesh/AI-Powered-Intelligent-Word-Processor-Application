from django.utils.dateparse import parse_date
from rest_framework import generics

from apps.common.permissions import IsAdministrator

from .models import AuditLog
from .serializers import AuditLogSerializer


class AuditLogListView(generics.ListAPIView):
    """Administrators: browse audit logs with filters (?user=&action=&object_id=&from=&to=&q=)."""

    serializer_class = AuditLogSerializer
    permission_classes = [IsAdministrator]

    def get_queryset(self):
        qs = AuditLog.objects.all()
        p = self.request.query_params
        if p.get("user"):
            qs = qs.filter(username__iexact=p["user"])
        if p.get("action"):
            qs = qs.filter(action=p["action"])
        if p.get("object_id"):
            qs = qs.filter(object_id=p["object_id"])
        if p.get("from") and parse_date(p["from"]):
            qs = qs.filter(timestamp__date__gte=parse_date(p["from"]))
        if p.get("to") and parse_date(p["to"]):
            qs = qs.filter(timestamp__date__lte=parse_date(p["to"]))
        if p.get("q"):
            qs = qs.filter(description__icontains=p["q"])
        return qs


class MyActivityView(generics.ListAPIView):
    """Any user: their own recent activity."""

    serializer_class = AuditLogSerializer

    def get_queryset(self):
        return AuditLog.objects.filter(user=self.request.user)[:200]

    def paginate_queryset(self, queryset):
        return None


class AuditActionsView(generics.GenericAPIView):
    permission_classes = [IsAdministrator]

    def get(self, request):
        from rest_framework.response import Response

        return Response([{"value": v, "label": label} for v, label in AuditLog.Action.choices])
