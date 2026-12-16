from django.core.management.base import BaseCommand

from apps.ai.engines.ngram import build_base_model, save_base_model


class Command(BaseCommand):
    help = "Build and cache the bundled offline language model (run at deploy time)."

    def handle(self, *args, **options):
        model = build_base_model()
        save_base_model(model)
        self.stdout.write(self.style.SUCCESS(f"Language model built: {len(model.unigrams)} words, {model.total} tokens."))
