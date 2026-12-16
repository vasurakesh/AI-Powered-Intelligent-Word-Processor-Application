from django.utils import timezone

from .models import UserSession


class SessionTrackingMiddleware:
    """Refreshes last_seen for tracked sessions (at most once a minute)
    and logs out sessions that were revoked from another device."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        key = request.session.session_key if hasattr(request, "session") else None
        if user is not None and user.is_authenticated and key:
            last = request.session.get("_tracked_at", 0)
            now = timezone.now().timestamp()
            if now - last > 60:
                updated = UserSession.objects.filter(session_key=key, user=user).update(last_seen=timezone.now())
                if not updated and request.session.get("_tracked_at"):
                    # Session was revoked elsewhere.
                    from django.contrib.auth import logout

                    logout(request)
                else:
                    if not updated:
                        from apps.common.utils import client_ip, user_agent

                        UserSession.objects.update_or_create(
                            session_key=key,
                            defaults={"user": user, "ip_address": client_ip(request), "user_agent": user_agent(request)},
                        )
                    request.session["_tracked_at"] = now
        return self.get_response(request)
