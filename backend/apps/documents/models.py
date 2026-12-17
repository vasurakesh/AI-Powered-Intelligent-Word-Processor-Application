import uuid

from django.conf import settings
from django.db import models


def default_layout():
    return {
        "pageSize": "A4",
        "orientation": "portrait",
        "margins": {"top": 25.4, "right": 25.4, "bottom": 25.4, "left": 25.4},  # millimetres
        "columns": 1,
        "header": "",
        "footer": "",
        "pageNumbers": {"enabled": False, "position": "footer", "alignment": "center", "format": "Page {PAGE} of {PAGES}"},
        "differentFirstPage": False,
    }


class DocumentMaster(models.Model):
    """Document metadata. Content lives in DocumentContent, history in DocumentVersion."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="documents")
    created_at = models.DateTimeField(auto_now_add=True)
    modified_at = models.DateTimeField(auto_now=True, db_index=True)
    last_modified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                         related_name="+")
    file_size = models.PositiveBigIntegerField(default=0, help_text="Size of the stored content in bytes")
    current_version = models.PositiveIntegerField(default=0)
    revision = models.PositiveIntegerField(default=0, help_text="Incremented on every content save (optimistic locking)")
    source_filename = models.CharField(max_length=255, blank=True)
    source_format = models.CharField(max_length=20, blank=True)
    is_deleted = models.BooleanField(default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "document_master"
        ordering = ["-modified_at"]
        indexes = [
            models.Index(fields=["created_by", "is_deleted", "-modified_at"]),
        ]

    def __str__(self):
        return self.name


class DocumentContent(models.Model):
    """The live (latest) content of a document."""

    document = models.OneToOneField(DocumentMaster, on_delete=models.CASCADE, primary_key=True, related_name="content")
    html = models.TextField(blank=True, default="")
    plain_text = models.TextField(blank=True, default="")
    layout = models.JSONField(default=default_layout)
    word_count = models.PositiveIntegerField(default=0)
    character_count = models.PositiveIntegerField(default=0)
    import_warnings = models.JSONField(default=list, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "document_content"


class DocumentVersion(models.Model):
    class Kind(models.TextChoices):
        CREATED = "created", "Created"
        MANUAL = "manual", "Manual save"
        AUTOSAVE = "autosave", "Autosave snapshot"
        IMPORT = "import", "Imported"
        RESTORE = "restore", "Restored"
        SAVE_AS = "save_as", "Save As"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(DocumentMaster, on_delete=models.CASCADE, related_name="versions")
    version_number = models.PositiveIntegerField()
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.MANUAL)
    label = models.CharField(max_length=255, blank=True)
    html = models.TextField(blank=True, default="")
    layout = models.JSONField(default=default_layout)
    word_count = models.PositiveIntegerField(default=0)
    size = models.PositiveBigIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "document_version"
        ordering = ["-version_number"]
        constraints = [models.UniqueConstraint(fields=["document", "version_number"], name="unique_document_version")]


class DocumentSharing(models.Model):
    class Permission(models.TextChoices):
        VIEW = "view", "Can view"
        EDIT = "edit", "Can edit"

    document = models.ForeignKey(DocumentMaster, on_delete=models.CASCADE, related_name="shares")
    shared_with = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="shared_documents")
    permission = models.CharField(max_length=10, choices=Permission.choices, default=Permission.VIEW)
    shared_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "document_sharing"
        constraints = [models.UniqueConstraint(fields=["document", "shared_with"], name="unique_document_share")]
        indexes = [models.Index(fields=["shared_with", "document"])]


def asset_upload_path(instance, filename):
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"
    return f"assets/{instance.document_id}/{instance.id}.{ext}"


class DocumentAsset(models.Model):
    """Images and other binary parts embedded in a document (stored privately, served with access checks)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(DocumentMaster, on_delete=models.CASCADE, related_name="assets")
    file = models.FileField(upload_to=asset_upload_path, max_length=300)
    content_type = models.CharField(max_length=100)
    size = models.PositiveBigIntegerField(default=0)
    original_name = models.CharField(max_length=255, blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "document_asset"

    @property
    def url(self) -> str:
        return f"/api/documents/{self.document_id}/assets/{self.id}/"


class DocumentRecent(models.Model):
    """When each user last opened a document (drives the "Recent" list)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    document = models.ForeignKey(DocumentMaster, on_delete=models.CASCADE, related_name="+")
    opened_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        db_table = "document_recent"
        constraints = [models.UniqueConstraint(fields=["user", "document"], name="unique_recent")]
        indexes = [models.Index(fields=["user", "-opened_at"])]


class DocumentComment(models.Model):
    """A review comment on a document (Word-style).

    A top-level comment starts a thread; replies point at it through ``parent``.
    The commented text is marked in the document HTML with
    ``<span data-comment-id="<thread id>">``, so the anchor moves with the text as
    it is edited. ``quote`` keeps a copy of the text that was selected, which is
    shown when the anchor has been deleted or the commenter could only view.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(DocumentMaster, on_delete=models.CASCADE, related_name="comments")
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="replies")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    author_name = models.CharField(max_length=150, blank=True, help_text="Preserved even if the user is deleted.")
    body = models.TextField()
    quote = models.CharField(max_length=500, blank=True)
    edited = models.BooleanField(default=False)
    resolved = models.BooleanField(default=False)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "document_comment"
        ordering = ["created_at"]
        indexes = [models.Index(fields=["document", "parent", "created_at"])]

    def __str__(self):
        return f"Comment by {self.author_name} on {self.document_id}"
