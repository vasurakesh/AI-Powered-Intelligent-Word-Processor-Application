from rest_framework import serializers

from apps.common.models import ApplicationSettings

from .models import AIRequestLog
from .netguard import EndpointNotAllowed, validate_local_endpoint


class BlockSerializer(serializers.Serializer):
    id = serializers.CharField(max_length=64)
    text = serializers.CharField(allow_blank=True, max_length=20000, trim_whitespace=False)
    kind = serializers.CharField(required=False, max_length=20, default="paragraph")
    complete = serializers.BooleanField(required=False, default=True)


class AnalyzeSerializer(serializers.Serializer):
    blocks = BlockSerializer(many=True, required=False)
    text = serializers.CharField(required=False, allow_blank=True, max_length=20000, trim_whitespace=False)
    context = serializers.CharField(required=False, allow_blank=True, max_length=200000, trim_whitespace=False)
    document_id = serializers.UUIDField(required=False, allow_null=True)


class PredictSerializer(serializers.Serializer):
    before = serializers.CharField(allow_blank=True, max_length=200000, trim_whitespace=False)
    after = serializers.CharField(required=False, allow_blank=True, max_length=200000, default="", trim_whitespace=False)
    context = serializers.CharField(required=False, allow_blank=True, max_length=200000, default="", trim_whitespace=False)
    completion = serializers.BooleanField(required=False, default=True)
    next_words = serializers.BooleanField(required=False, default=True)
    document_id = serializers.UUIDField(required=False, allow_null=True)


class AssistSerializer(serializers.Serializer):
    operation = serializers.CharField(max_length=40)
    text = serializers.CharField(max_length=60000, trim_whitespace=False)
    options = serializers.DictField(required=False, default=dict)
    context = serializers.CharField(required=False, allow_blank=True, max_length=200000, default="", trim_whitespace=False)
    document_id = serializers.UUIDField(required=False, allow_null=True)


class ApplicationSettingsSerializer(serializers.ModelSerializer):
    """Administrator view. The API key is write-only and never returned."""

    ai_api_key = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=500)
    clear_api_key = serializers.BooleanField(write_only=True, required=False, default=False)
    has_api_key = serializers.BooleanField(read_only=True)
    updated_by = serializers.CharField(source="updated_by.username", read_only=True, default=None)

    class Meta:
        model = ApplicationSettings
        exclude = ["id", "singleton", "ai_api_key_encrypted"]
        read_only_fields = ["updated_at"]

    def _check_url(self, value):
        if value:
            try:
                validate_local_endpoint(value)
            except EndpointNotAllowed as exc:
                raise serializers.ValidationError(str(exc))
        return value

    def validate_ai_api_endpoint(self, value):
        return self._check_url(value)

    def validate_ai_local_server_url(self, value):
        return self._check_url(value)

    def validate_languagetool_url(self, value):
        return self._check_url(value)

    def validate_libretranslate_url(self, value):
        return self._check_url(value)

    def validate_translation_languages(self, value):
        if not isinstance(value, list) or not all(isinstance(v, str) and 0 < len(v) <= 40 for v in value):
            raise serializers.ValidationError("Provide a list of language names.")
        return value[:100]

    def update(self, instance, validated_data):
        key = validated_data.pop("ai_api_key", None)
        clear = validated_data.pop("clear_api_key", False)
        if clear:
            instance.set_api_key("")
        elif key:
            instance.set_api_key(key)
        return super().update(instance, validated_data)


class PublicSettingsSerializer(serializers.ModelSerializer):
    """Settings the editor needs; contains nothing sensitive."""

    languages = serializers.ListField(read_only=True)
    llm_configured = serializers.SerializerMethodField()
    live_proofread = serializers.SerializerMethodField()

    class Meta:
        model = ApplicationSettings
        fields = ["live_proofread", "ai_provider", "ai_model", "ai_fast_model", "grammar_check_enabled", "spell_check_enabled", "style_suggestions_enabled",
                  "sentence_prediction_enabled", "next_word_prediction_enabled", "ai_assistant_enabled",
                  "ai_indicator_enabled", "ai_debounce_ms", "prediction_debounce_ms", "autosave_interval_seconds",
                  "max_upload_mb", "languages", "llm_configured", "translation_provider", "grammar_provider"]

    def get_llm_configured(self, obj):
        from .service import build_llm

        return build_llm(obj) is not None

    def get_live_proofread(self, obj):
        """Whether live checking runs the local language model (the editor then sends a proofread pass)."""
        return obj.grammar_provider in {"auto", "llm"} and self.get_llm_configured(obj)


class AIRequestLogSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", default=None, read_only=True)

    class Meta:
        model = AIRequestLog
        fields = ["id", "username", "request_type", "operation", "provider", "model", "document_id", "input_chars",
                  "output_chars", "latency_ms", "success", "cached", "error_message", "created_at"]
