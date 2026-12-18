from rest_framework import serializers

from .models import DocumentTemplate


class TemplateListSerializer(serializers.ModelSerializer):
    created_by_name = serializers.SerializerMethodField()
    can_edit = serializers.SerializerMethodField()

    class Meta:
        model = DocumentTemplate
        fields = ["id", "name", "description", "shared", "source_filename", "created_by_name", "can_edit", "created_at", "updated_at"]

    def get_created_by_name(self, obj) -> str:
        user = obj.created_by
        return user.get_full_name() or user.username

    def get_can_edit(self, obj) -> bool:
        user = self.context["request"].user
        return obj.created_by_id == user.id or user.is_administrator


class TemplateDetailSerializer(TemplateListSerializer):
    class Meta(TemplateListSerializer.Meta):
        fields = TemplateListSerializer.Meta.fields + ["html", "layout"]


class TemplateWriteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    html = serializers.CharField(required=False, allow_blank=True, max_length=50_000_000, trim_whitespace=False)
    layout = serializers.JSONField(required=False)
    shared = serializers.BooleanField(required=False)


class TemplateUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120, required=False)
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    shared = serializers.BooleanField(required=False)
