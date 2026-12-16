from django.conf import settings
from django.db import models


class AIRequestLog(models.Model):
    class RequestType(models.TextChoices):
        ANALYZE = "analyze", "Grammar / spelling analysis"
        PREDICT = "predict", "Prediction"
        ASSIST = "assist", "Assistant operation"
        TEST = "test", "Connection test"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="ai_requests")
    request_type = models.CharField(max_length=20, choices=RequestType.choices, db_index=True)
    operation = models.CharField(max_length=40, blank=True)
    provider = models.CharField(max_length=40, blank=True)
    model = models.CharField(max_length=200, blank=True)
    document_id = models.UUIDField(null=True, blank=True, db_index=True)
    input_chars = models.PositiveIntegerField(default=0)
    output_chars = models.PositiveIntegerField(default=0)
    latency_ms = models.PositiveIntegerField(default=0)
    success = models.BooleanField(default=True)
    cached = models.BooleanField(default=False)
    error_message = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "ai_request_log"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"]), models.Index(fields=["request_type", "-created_at"])]
