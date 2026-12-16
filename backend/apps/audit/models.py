from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    """Immutable record of security-relevant and document actions."""

    class Action(models.TextChoices):
        LOGIN = "login", "Login"
        LOGIN_FAILED = "login_failed", "Login failed"
        LOGOUT = "logout", "Logout"
        PASSWORD_CHANGED = "password_changed", "Password changed"
        PASSWORD_RESET = "password_reset", "Password reset by administrator"
        USER_CREATED = "user_created", "User created"
        USER_UPDATED = "user_updated", "User updated"
        USER_DEACTIVATED = "user_deactivated", "User deactivated"
        SESSION_REVOKED = "session_revoked", "Session revoked"
        DOC_CREATED = "document_created", "Document created"
        DOC_OPENED = "document_opened", "Document opened"
        DOC_SAVED = "document_saved", "Document saved"
        DOC_RENAMED = "document_renamed", "Document renamed"
        DOC_DELETED = "document_deleted", "Document deleted"
        DOC_RESTORED = "document_restored", "Document restored from trash"
        DOC_DUPLICATED = "document_duplicated", "Document duplicated"
        DOC_UPLOADED = "document_uploaded", "Document uploaded"
        DOC_DOWNLOADED = "document_downloaded", "Document downloaded"
        DOC_EXPORTED_PDF = "document_exported_pdf", "Document exported to PDF"
        VERSION_RESTORED = "version_restored", "Version restored"
        DOC_SHARED = "document_shared", "Document shared"
        DOC_UNSHARED = "document_unshared", "Document sharing removed"
        SETTINGS_CHANGED = "settings_changed", "Application settings changed"
        ACCESS_DENIED = "access_denied", "Access denied"

    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    username = models.CharField(max_length=150, blank=True, help_text="Preserved even if the user is deleted.")
    action = models.CharField(max_length=40, choices=Action.choices, db_index=True)
    object_type = models.CharField(max_length=40, blank=True)
    object_id = models.CharField(max_length=64, blank=True, db_index=True)
    description = models.CharField(max_length=500, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "audit_log"
        ordering = ["-timestamp"]
        indexes = [models.Index(fields=["user", "-timestamp"]), models.Index(fields=["action", "-timestamp"])]

    def __str__(self):
        return f"{self.timestamp:%Y-%m-%d %H:%M} {self.username} {self.action}"
