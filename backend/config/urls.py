from django.contrib import admin
from django.urls import include, path

from apps.common.views import health, readiness

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("api/health/", health, name="health"),
    path("api/health/ready/", readiness, name="readiness"),
    path("api/auth/", include("apps.accounts.urls")),
    path("api/documents/", include("apps.documents.urls")),
    path("api/templates/", include("apps.doctemplates.urls")),
    path("api/ai/", include("apps.ai.urls")),
    path("api/audit/", include("apps.audit.urls")),
]
