import logging

from apps.common.utils import client_ip, user_agent

from .models import AuditLog

logger = logging.getLogger("apps.audit")


def log_event(action, request=None, user=None, obj=None, description="", object_type="", object_id="", **metadata):
    """Write an audit entry. Never raises: auditing must not break the request."""
    try:
        if user is None and request is not None and getattr(request, "user", None) and request.user.is_authenticated:
            user = request.user
        if obj is not None:
            object_type = object_type or obj.__class__.__name__
            object_id = object_id or str(getattr(obj, "id", getattr(obj, "pk", "")))
        return AuditLog.objects.create(
            user=user if (user is not None and getattr(user, "pk", None)) else None,
            username=getattr(user, "username", "") or metadata.pop("username", ""),
            action=action,
            object_type=object_type,
            object_id=str(object_id)[:64],
            description=description[:500],
            ip_address=client_ip(request),
            user_agent=user_agent(request),
            metadata=metadata,
        )
    except Exception:  # pragma: no cover
        logger.exception("Failed to write audit log entry for %s", action)
        return None
