import uuid

from django.conf import settings
from django.db import models


class DocumentTemplate(models.Model):
    """A reusable starting point for new documents (uploaded .docx or saved from a document).

    Images are stored inline as data: URIs so a template is self-contained and documents created
    from it do not depend on another document's assets.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=255, blank=True)
    html = models.TextField(blank=True)
    layout = models.JSONField(default=dict, blank=True)
    # Visible to every user; only administrators can share a template.
    shared = models.BooleanField(default=False, db_index=True)
    source_filename = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="document_templates")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name
