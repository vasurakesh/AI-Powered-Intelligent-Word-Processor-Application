from rest_framework import serializers

from .models import DocumentMaster, DocumentSharing, DocumentVersion


class UserRefField(serializers.Field):
    def to_representation(self, user):
        if user is None:
            return None
        return {"id": user.id, "username": user.username, "name": user.full_display_name}


class DocumentListSerializer(serializers.ModelSerializer):
    created_by = UserRefField(read_only=True)
    last_modified_by = UserRefField(read_only=True)
    permission = serializers.SerializerMethodField()
    word_count = serializers.IntegerField(source="content.word_count", read_only=True)
    last_opened_at = serializers.DateTimeField(read_only=True, required=False)
    shared = serializers.SerializerMethodField()

    class Meta:
        model = DocumentMaster
        fields = ["id", "name", "created_by", "created_at", "modified_at", "last_modified_by", "file_size",
                  "current_version", "revision", "source_filename", "is_deleted", "deleted_at", "permission",
                  "word_count", "last_opened_at", "shared"]

    def get_permission(self, obj):
        user = self.context["request"].user
        if obj.created_by_id == user.id:
            return "owner"
        perms = getattr(obj, "_share_permission", None)
        if perms:
            return perms
        share = next((s for s in obj.shares.all() if s.shared_with_id == user.id), None)
        return share.permission if share else None

    def get_shared(self, obj):
        return len(obj.shares.all()) > 0


class DocumentDetailSerializer(DocumentListSerializer):
    html = serializers.CharField(source="content.html", read_only=True)
    layout = serializers.JSONField(source="content.layout", read_only=True)
    character_count = serializers.IntegerField(source="content.character_count", read_only=True)
    import_warnings = serializers.JSONField(source="content.import_warnings", read_only=True)

    class Meta(DocumentListSerializer.Meta):
        fields = DocumentListSerializer.Meta.fields + ["html", "layout", "character_count", "import_warnings"]


class DocumentCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    html = serializers.CharField(required=False, allow_blank=True, max_length=50_000_000)
    layout = serializers.JSONField(required=False)


class DocumentRenameSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Name cannot be empty.")
        if any(ch in value for ch in '\\/:*?"<>|'):
            raise serializers.ValidationError('Name cannot contain any of \\ / : * ? " < > |')
        return value


class ContentSaveSerializer(serializers.Serializer):
    html = serializers.CharField(allow_blank=True, max_length=50_000_000, trim_whitespace=False)
    layout = serializers.JSONField(required=False)
    base_revision = serializers.IntegerField(required=False, allow_null=True)
    manual = serializers.BooleanField(default=False)
    label = serializers.CharField(required=False, allow_blank=True, max_length=255)
    force = serializers.BooleanField(default=False)


class SaveAsSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)
    html = serializers.CharField(allow_blank=True, max_length=50_000_000, trim_whitespace=False)
    layout = serializers.JSONField(required=False)


class VersionSerializer(serializers.ModelSerializer):
    created_by = UserRefField(read_only=True)

    class Meta:
        model = DocumentVersion
        fields = ["id", "version_number", "kind", "label", "word_count", "size", "created_by", "created_at"]


class VersionDetailSerializer(VersionSerializer):
    class Meta(VersionSerializer.Meta):
        fields = VersionSerializer.Meta.fields + ["html", "layout"]


class SharingSerializer(serializers.ModelSerializer):
    shared_with = UserRefField(read_only=True)
    shared_by = UserRefField(read_only=True)
    username = serializers.CharField(write_only=True)

    class Meta:
        model = DocumentSharing
        fields = ["id", "shared_with", "permission", "shared_by", "created_at", "username"]
