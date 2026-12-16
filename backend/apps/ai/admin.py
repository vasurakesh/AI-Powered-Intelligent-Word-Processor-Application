from django.contrib import admin

from apps.common.models import ApplicationSettings

from .models import AIRequestLog


@admin.register(AIRequestLog)
class AIRequestLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "user", "request_type", "operation", "provider", "latency_ms", "success", "cached")
    list_filter = ("request_type", "provider", "success")


@admin.register(ApplicationSettings)
class ApplicationSettingsAdmin(admin.ModelAdmin):
    exclude = ("ai_api_key_encrypted",)
