from django.conf import settings
from django.core.cache import cache
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from .crypto import decrypt_secret, encrypt_secret

SETTINGS_CACHE_KEY = "application-settings-v1"


class ApplicationSettings(models.Model):
    """Singleton holding administrator-configurable runtime settings."""

    class AIProvider(models.TextChoices):
        BUILTIN = "builtin", "Built-in offline engines (no LLM)"
        OLLAMA = "ollama", "Ollama (local LLM server)"
        OPENAI_COMPATIBLE = "openai_compatible", "OpenAI-compatible local server (llama.cpp, vLLM, LocalAI, LM Studio)"

    class GrammarProvider(models.TextChoices):
        AUTO = "auto", "Automatic: local LLM proofreading when an LLM is configured, plus built-in"
        BUILTIN = "builtin", "Built-in rule engine"
        LANGUAGETOOL = "languagetool", "LanguageTool (self-hosted) + built-in"
        LLM = "llm", "Local LLM + built-in"

    class TranslationProvider(models.TextChoices):
        LLM = "llm", "Local LLM"
        LIBRETRANSLATE = "libretranslate", "LibreTranslate (self-hosted)"

    class PredictionSource(models.TextChoices):
        AUTO = "auto", "Automatic (LLM when available, otherwise statistical)"
        NGRAM = "ngram", "Statistical language model only (fastest)"
        LLM = "llm", "Local LLM only"

    singleton = models.PositiveSmallIntegerField(default=1, unique=True, editable=False)

    # AI provider
    ai_provider = models.CharField(max_length=30, choices=AIProvider.choices, default=AIProvider.BUILTIN)
    ai_model = models.CharField(max_length=200, blank=True)
    ai_fast_model = models.CharField(max_length=200, blank=True, help_text="Optional smaller model for live proofreading and "
                                     "predictions (e.g. qwen3:8b). Empty = use the main model.")
    ai_api_endpoint = models.CharField(max_length=500, blank=True, help_text="Base URL for OpenAI-compatible servers, e.g. http://llm:8080/v1")
    ai_local_server_url = models.CharField(max_length=500, blank=True, help_text="Ollama URL, e.g. http://ollama:11434")
    ai_api_key_encrypted = models.TextField(blank=True)
    ai_temperature = models.FloatField(default=0.3, validators=[MinValueValidator(0.0), MaxValueValidator(2.0)])
    ai_max_context_chars = models.PositiveIntegerField(default=4000, validators=[MinValueValidator(200), MaxValueValidator(200000)])
    ai_max_output_tokens = models.PositiveIntegerField(default=512, validators=[MinValueValidator(16), MaxValueValidator(8192)])
    ai_timeout_seconds = models.PositiveIntegerField(default=60, validators=[MinValueValidator(2), MaxValueValidator(600)])

    # Grammar
    grammar_provider = models.CharField(max_length=20, choices=GrammarProvider.choices, default=GrammarProvider.AUTO)
    languagetool_url = models.CharField(max_length=500, blank=True, default="http://languagetool:8010")
    translation_provider = models.CharField(max_length=20, choices=TranslationProvider.choices, default=TranslationProvider.LLM)
    libretranslate_url = models.CharField(max_length=500, blank=True, default="http://libretranslate:5000")
    prediction_source = models.CharField(max_length=10, choices=PredictionSource.choices, default=PredictionSource.AUTO)

    # Feature toggles
    grammar_check_enabled = models.BooleanField(default=True)
    spell_check_enabled = models.BooleanField(default=True)
    style_suggestions_enabled = models.BooleanField(default=True)
    sentence_prediction_enabled = models.BooleanField(default=True)
    next_word_prediction_enabled = models.BooleanField(default=True)
    ai_assistant_enabled = models.BooleanField(default=True)
    ai_indicator_enabled = models.BooleanField(default=True)

    # Timing
    ai_debounce_ms = models.PositiveIntegerField(default=600, validators=[MinValueValidator(100), MaxValueValidator(10000)])
    prediction_debounce_ms = models.PositiveIntegerField(default=350, validators=[MinValueValidator(100), MaxValueValidator(10000)])
    autosave_interval_seconds = models.PositiveIntegerField(default=30, validators=[MinValueValidator(5), MaxValueValidator(3600)])
    version_snapshot_minutes = models.PositiveIntegerField(default=10, validators=[MinValueValidator(1), MaxValueValidator(1440)])

    # Documents
    max_upload_mb = models.PositiveIntegerField(default=25, validators=[MinValueValidator(1), MaxValueValidator(500)])
    max_versions_per_document = models.PositiveIntegerField(default=100, validators=[MinValueValidator(5), MaxValueValidator(5000)])
    translation_languages = models.JSONField(default=list, blank=True)

    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "application_settings"
        verbose_name_plural = "application settings"

    DEFAULT_LANGUAGES = ["English", "Hindi", "French", "German", "Spanish", "Portuguese", "Italian", "Dutch",
                         "Arabic", "Chinese", "Japanese", "Korean", "Russian", "Tamil", "Telugu", "Bengali", "Marathi"]

    @classmethod
    def load(cls) -> "ApplicationSettings":
        cached = cache.get(SETTINGS_CACHE_KEY)
        if cached is not None:
            return cached
        defaults = settings.APP_DEFAULTS
        obj, created = cls.objects.get_or_create(
            singleton=1,
            defaults={
                "ai_provider": defaults["AI_PROVIDER"],
                "ai_model": defaults["AI_MODEL"],
                "ai_api_endpoint": defaults["AI_API_ENDPOINT"],
                "ai_local_server_url": defaults["AI_LOCAL_SERVER_URL"],
                "grammar_provider": defaults["GRAMMAR_PROVIDER"],
                "languagetool_url": defaults["LANGUAGETOOL_URL"],
                "max_upload_mb": defaults["MAX_UPLOAD_MB"],
                "translation_languages": cls.DEFAULT_LANGUAGES,
            },
        )
        if created and defaults["AI_API_KEY"]:
            obj.set_api_key(defaults["AI_API_KEY"])
            obj.save()
        cache.set(SETTINGS_CACHE_KEY, obj, 30)
        return obj

    def save(self, *args, **kwargs):
        self.singleton = 1
        super().save(*args, **kwargs)
        cache.delete(SETTINGS_CACHE_KEY)

    def set_api_key(self, value: str):
        self.ai_api_key_encrypted = encrypt_secret(value) if value else ""

    def get_api_key(self) -> str:
        return decrypt_secret(self.ai_api_key_encrypted)

    @property
    def has_api_key(self) -> bool:
        return bool(self.ai_api_key_encrypted)

    @property
    def languages(self) -> list[str]:
        return self.translation_languages or self.DEFAULT_LANGUAGES
