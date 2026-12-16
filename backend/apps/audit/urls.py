from django.urls import path

from .views import AuditActionsView, AuditLogListView, MyActivityView

urlpatterns = [
    path("", AuditLogListView.as_view(), name="audit-list"),
    path("actions/", AuditActionsView.as_view(), name="audit-actions"),
    path("mine/", MyActivityView.as_view(), name="audit-mine"),
]
