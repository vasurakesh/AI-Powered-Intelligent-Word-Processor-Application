from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("users", views.AdminUserViewSet, basename="admin-users")

urlpatterns = [
    path("csrf/", views.CsrfView.as_view(), name="csrf"),
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", views.LogoutView.as_view(), name="logout"),
    path("me/", views.MeView.as_view(), name="me"),
    path("settings/", views.UserSettingsView.as_view(), name="user-settings"),
    path("password/", views.PasswordChangeView.as_view(), name="password-change"),
    path("sessions/", views.SessionListView.as_view(), name="sessions"),
    path("sessions/revoke-others/", views.SessionRevokeOthersView.as_view(), name="sessions-revoke-others"),
    path("sessions/<int:pk>/", views.SessionRevokeView.as_view(), name="session-revoke"),
    path("token/", views.ApiTokenView.as_view(), name="api-token"),
    path("lookup/", views.UserLookupView.as_view(), name="user-lookup"),
    path("", include(router.urls)),
]
