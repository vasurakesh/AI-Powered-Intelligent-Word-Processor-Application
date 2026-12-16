from django.conf import settings
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.utils.decorators import method_decorator
from rest_framework import generics, status, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.audit.models import AuditLog
from apps.audit.services import log_event
from apps.common.permissions import IsAdministrator
from apps.common.utils import client_ip

from .models import UserMaster, UserSession, UserSettings
from .serializers import (AdminUserSerializer, LoginSerializer, PasswordChangeSerializer, UserLookupSerializer,
                          UserSerializer, UserSessionSerializer, UserSettingsSerializer)


def _lockout_key(username: str, ip: str | None) -> str:
    return f"login-fail:{username.lower()}:{ip or '-'}"


def _session_payload(user, request):
    prefs, _ = UserSettings.objects.get_or_create(user=user)
    return {"user": UserSerializer(user).data, "settings": UserSettingsSerializer(prefs).data}


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfView(APIView):
    """Sets the CSRF cookie and reports whether the caller is logged in."""

    permission_classes = [AllowAny]

    def get(self, request):
        if request.user.is_authenticated:
            return Response({"authenticated": True, **_session_payload(request.user, request)})
        return Response({"authenticated": False})


@method_decorator(csrf_protect, name="dispatch")
@method_decorator(ensure_csrf_cookie, name="dispatch")
class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        username = serializer.validated_data["username"].strip()
        key = _lockout_key(username, client_ip(request))
        failures = cache.get(key, 0)
        if failures >= settings.LOGIN_MAX_FAILED_ATTEMPTS:
            return Response({"detail": "Too many failed attempts. Try again later."}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        user = authenticate(request, username=username, password=serializer.validated_data["password"])
        if user is None:
            cache.set(key, failures + 1, settings.LOGIN_LOCKOUT_SECONDS)
            log_event(AuditLog.Action.LOGIN_FAILED, request=request, description=f"Failed login for '{username[:60]}'",
                      username=username[:150])
            return Response({"detail": "Invalid username or password."}, status=status.HTTP_400_BAD_REQUEST)
        cache.delete(key)
        login(request, user)
        log_event(AuditLog.Action.LOGIN, request=request, user=user, description="User logged in")
        return Response(_session_payload(user, request))


class LogoutView(APIView):
    def post(self, request):
        log_event(AuditLog.Action.LOGOUT, request=request, description="User logged out")
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(generics.RetrieveUpdateAPIView):
    serializer_class = UserSerializer

    def get_object(self):
        return self.request.user


class UserSettingsView(generics.RetrieveUpdateAPIView):
    serializer_class = UserSettingsSerializer

    def get_object(self):
        prefs, _ = UserSettings.objects.get_or_create(user=self.request.user)
        return prefs


class PasswordChangeView(APIView):
    def post(self, request):
        serializer = PasswordChangeSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = request.user
        user.set_password(serializer.validated_data["new_password"])
        user.password_changed_at = timezone.now()
        user.must_change_password = False
        user.save()
        update_session_auth_hash(request, user)
        # Revoke every other session after a password change.
        others = UserSession.objects.filter(user=user).exclude(session_key=request.session.session_key)
        Session.objects.filter(session_key__in=list(others.values_list("session_key", flat=True))).delete()
        others.delete()
        Token.objects.filter(user=user).delete()
        log_event(AuditLog.Action.PASSWORD_CHANGED, request=request, description="Password changed")
        return Response({"detail": "Password updated."})


class SessionListView(APIView):
    def get(self, request):
        sessions = UserSession.objects.filter(user=request.user)
        return Response(UserSessionSerializer(sessions, many=True, context={"request": request}).data)


class SessionRevokeView(APIView):
    def delete(self, request, pk):
        session = UserSession.objects.filter(user=request.user, pk=pk).first()
        if session is None:
            return Response({"detail": "Session not found."}, status=status.HTTP_404_NOT_FOUND)
        Session.objects.filter(session_key=session.session_key).delete()
        session.delete()
        log_event(AuditLog.Action.SESSION_REVOKED, request=request, description="Session revoked")
        return Response(status=status.HTTP_204_NO_CONTENT)


class SessionRevokeOthersView(APIView):
    def post(self, request):
        others = UserSession.objects.filter(user=request.user).exclude(session_key=request.session.session_key)
        keys = list(others.values_list("session_key", flat=True))
        Session.objects.filter(session_key__in=keys).delete()
        others.delete()
        log_event(AuditLog.Action.SESSION_REVOKED, request=request, description=f"Revoked {len(keys)} other sessions")
        return Response({"revoked": len(keys)})


class ApiTokenView(APIView):
    """Personal API token for scripted access (Authorization: Token <key>)."""

    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        token = Token.objects.create(user=request.user)
        return Response({"token": token.key})

    def delete(self, request):
        Token.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class UserLookupView(generics.ListAPIView):
    """Search active users by username/name (used when sharing documents)."""

    serializer_class = UserLookupSerializer

    def get_queryset(self):
        q = (self.request.query_params.get("q") or "").strip()
        if len(q) < 2:
            return UserMaster.objects.none()
        return (UserMaster.objects.filter(is_active=True)
                .filter(Q(username__icontains=q) | Q(display_name__icontains=q) | Q(first_name__icontains=q)
                        | Q(last_name__icontains=q))
                .exclude(pk=self.request.user.pk)[:20])

    def paginate_queryset(self, queryset):
        return None


class AdminUserViewSet(viewsets.ModelViewSet):
    """Administrator user management."""

    serializer_class = AdminUserSerializer
    permission_classes = [IsAdministrator]
    http_method_names = ["get", "post", "patch", "delete"]

    def get_queryset(self):
        qs = UserMaster.objects.all().order_by("username")
        q = self.request.query_params.get("q")
        if q:
            qs = qs.filter(Q(username__icontains=q) | Q(email__icontains=q) | Q(display_name__icontains=q))
        return qs

    def perform_create(self, serializer):
        user = serializer.save()
        log_event(AuditLog.Action.USER_CREATED, request=self.request, obj=user, description=f"Created user {user.username}")

    def perform_update(self, serializer):
        user = serializer.save()
        if self.request.data.get("password"):
            log_event(AuditLog.Action.PASSWORD_RESET, request=self.request, obj=user,
                      description=f"Password reset for {user.username}")
        log_event(AuditLog.Action.USER_UPDATED, request=self.request, obj=user, description=f"Updated user {user.username}",
                  fields=sorted(k for k in self.request.data.keys() if k != "password"))

    def destroy(self, request, *args, **kwargs):
        """Users are deactivated, never hard-deleted, to keep document ownership and audit history."""
        user = self.get_object()
        if user.pk == request.user.pk:
            return Response({"detail": "You cannot deactivate your own account."}, status=status.HTTP_400_BAD_REQUEST)
        user.is_active = False
        user.save(update_fields=["is_active"])
        keys = list(UserSession.objects.filter(user=user).values_list("session_key", flat=True))
        Session.objects.filter(session_key__in=keys).delete()
        UserSession.objects.filter(user=user).delete()
        log_event(AuditLog.Action.USER_DEACTIVATED, request=request, obj=user, description=f"Deactivated {user.username}")
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        user = self.get_object()
        user.is_active = True
        user.save(update_fields=["is_active"])
        log_event(AuditLog.Action.USER_UPDATED, request=request, obj=user, description=f"Reactivated {user.username}")
        return Response(AdminUserSerializer(user).data)
