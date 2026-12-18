"""Show or change the AI provider settings from the command line (no browser needed on the server).

    python manage.py configure_ai                                   # show current settings
    python manage.py configure_ai --provider ollama --model llama3.2:3b
    python manage.py configure_ai --fast-model qwen3:8b             # smaller model for live checks ("" = main model)
    python manage.py configure_ai --provider openai_compatible --url http://llm:8080/v1 --model local
    python manage.py configure_ai --provider builtin                # offline engines only
    python manage.py configure_ai --check                           # test the connection

The same settings can be changed by an administrator in Administration > AI providers.
"""
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError

from apps.ai.netguard import EndpointNotAllowed, validate_local_endpoint
from apps.common.models import SETTINGS_CACHE_KEY, ApplicationSettings


class Command(BaseCommand):
    help = "Show or change the AI provider (builtin, ollama, openai_compatible), model and server URL."

    def add_arguments(self, parser):
        parser.add_argument("--provider", choices=[c for c, _ in ApplicationSettings.AIProvider.choices])
        parser.add_argument("--model", help="Model name, e.g. llama3.2:3b")
        parser.add_argument("--fast-model", help="Smaller model for live proofreading and predictions, e.g. qwen3:8b "
                                                 "(empty string = use the main model)")
        parser.add_argument("--url", help="Server URL (Ollama: http://ollama:11434; OpenAI-compatible: http://host:port/v1)")
        parser.add_argument("--prediction-source", choices=["auto", "ngram", "llm"])
        parser.add_argument("--timeout", type=int, help="Seconds to wait for the model (CPU-only servers need more)")
        parser.add_argument("--check", action="store_true", help="Test the connection after saving")

    def handle(self, *args, **opts):
        app = ApplicationSettings.load()
        app = ApplicationSettings.objects.get(pk=app.pk)  # fresh row, not the cached copy
        changed = []
        if opts["provider"]:
            app.ai_provider = opts["provider"]
            changed.append("ai_provider")
        if opts["model"] is not None:
            app.ai_model = opts["model"].strip()
            changed.append("ai_model")
        if opts["fast_model"] is not None:
            app.ai_fast_model = opts["fast_model"].strip()
            changed.append("ai_fast_model")
        if opts["url"]:
            try:
                validate_local_endpoint(opts["url"])
            except EndpointNotAllowed as exc:
                raise CommandError(str(exc))
            field = "ai_api_endpoint" if app.ai_provider == ApplicationSettings.AIProvider.OPENAI_COMPATIBLE else "ai_local_server_url"
            setattr(app, field, opts["url"].rstrip("/"))
            changed.append(field)
        if opts["prediction_source"]:
            app.prediction_source = opts["prediction_source"]
            changed.append("prediction_source")
        if opts["timeout"]:
            if not 2 <= opts["timeout"] <= 600:
                raise CommandError("--timeout must be between 2 and 600 seconds.")
            app.ai_timeout_seconds = opts["timeout"]
            changed.append("ai_timeout_seconds")
        if changed:
            app.save(update_fields=changed + ["updated_at"])
            cache.delete(SETTINGS_CACHE_KEY)
            self.stdout.write(self.style.SUCCESS("AI settings saved."))

        url = app.ai_api_endpoint if app.ai_provider == ApplicationSettings.AIProvider.OPENAI_COMPATIBLE else app.ai_local_server_url
        self.stdout.write(f"Provider:   {app.ai_provider}")
        self.stdout.write(f"Model:      {app.ai_model or '-'}")
        self.stdout.write(f"Fast model: {app.ai_fast_model or '(same as model)'}")
        self.stdout.write(f"Server URL: {url or '-'}")
        self.stdout.write(f"Timeout:    {app.ai_timeout_seconds}s   Prediction source: {app.prediction_source}")

        if opts["check"]:
            from apps.ai.service import AIService

            result = AIService(None).test_connection()
            for name, res in result["results"].items():
                status = "OK" if res.get("ok") else "FAILED"
                detail = res.get("error") or res.get("detail") or res.get("sample") or ""
                self.stdout.write(f"{name}: {status} {detail}")
            if not result["ok"]:
                raise CommandError("Connection test failed.")
