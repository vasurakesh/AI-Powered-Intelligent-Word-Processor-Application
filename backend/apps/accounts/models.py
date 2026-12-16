import uuid

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models


class UserMaster(AbstractUser):
    """Application user. Roles: administrator, user."""

    class Role(models.TextChoices):
        ADMINISTRATOR = "administrator", "Administrator"
        USER = "user", "Normal User"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.USER, db_index=True)
    display_name = models.CharField(max_length=150, blank=True)
    job_title = models.CharField(max_length=150, blank=True)
    department = models.CharField(max_length=150, blank=True)
    password_changed_at = models.DateTimeField(null=True, blank=True)
    must_change_password = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "user_master"
        verbose_name = "user"
        ordering = ["username"]

    @property
    def is_administrator(self) -> bool:
        return self.role == self.Role.ADMINISTRATOR or self.is_superuser

    @property
    def full_display_name(self) -> str:
        return self.display_name or self.get_full_name() or self.username

    def save(self, *args, **kwargs):
        # Keep Django admin access aligned with the application role.
        if self.role == self.Role.ADMINISTRATOR:
            self.is_staff = True
        super().save(*args, **kwargs)


class UserSettings(models.Model):
    """Per-user editor and AI preferences."""

    class Theme(models.TextChoices):
        LIGHT = "light", "Light"
        DARK = "dark", "Dark"
        SYSTEM = "system", "System"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="preferences")
    theme = models.CharField(max_length=10, choices=Theme.choices, default=Theme.LIGHT)
    grammar_check_enabled = models.BooleanField(default=True)
    spell_check_enabled = models.BooleanField(default=True)
    sentence_prediction_enabled = models.BooleanField(default=True)
    next_word_prediction_enabled = models.BooleanField(default=True)
    style_suggestions_enabled = models.BooleanField(default=True)
    show_ai_indicator = models.BooleanField(default=True)
    ai_panel_open = models.BooleanField(default=True)
    autosave_interval_seconds = models.PositiveIntegerField(null=True, blank=True, help_text="Override the system default.")
    default_font_family = models.CharField(max_length=80, default="Calibri")
    default_font_size = models.PositiveSmallIntegerField(default=11)
    language = models.CharField(max_length=10, default="en")
    personal_dictionary = models.JSONField(default=list, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "user_settings"


class UserSession(models.Model):
    """Tracks active login sessions so users can review and revoke them."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="login_sessions")
    session_key = models.CharField(max_length=40, unique=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        db_table = "user_session"
        ordering = ["-last_seen"]
