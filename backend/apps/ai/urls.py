from django.urls import path

from . import views

urlpatterns = [
    path("analyze/", views.AnalyzeView.as_view(), name="ai-analyze"),
    path("proofread/", views.ProofreadView.as_view(), name="ai-proofread"),
    path("predict/", views.PredictView.as_view(), name="ai-predict"),
    path("assist/", views.AssistView.as_view(), name="ai-assist"),
    path("config/", views.PublicConfigView.as_view(), name="ai-config"),
    path("status/", views.StatusView.as_view(), name="ai-status"),
    path("speech/", views.SpeechStatusView.as_view(), name="ai-speech"),
    path("settings/", views.AdminSettingsView.as_view(), name="ai-settings"),
    path("settings/test/", views.TestConnectionView.as_view(), name="ai-test"),
    path("models/", views.ModelListView.as_view(), name="ai-models"),
    path("logs/", views.AIRequestLogView.as_view(), name="ai-logs"),
    path("usage/", views.AIUsageStatsView.as_view(), name="ai-usage"),
]
