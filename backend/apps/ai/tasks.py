import logging

from celery import shared_task
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger("apps.ai")

MAX_PERSONAL_CORPUS_CHARS = 3_000_000


@shared_task(ignore_result=True)
def update_user_language_model(user_id: int):
    """Retrain the user's personal n-gram model from their own documents.

    Debounced with the cache so rapid autosaves trigger at most one rebuild per minute.
    """
    from django.core.cache import cache

    from apps.documents.models import DocumentContent

    from .engines.ngram import train_personal_model

    lock_key = f"ai:personal-model-lock:{user_id}"
    if not cache.add(lock_key, "1", 60):
        return
    texts, total = [], 0
    qs = (DocumentContent.objects.filter(document__created_by_id=user_id, document__is_deleted=False)
          .order_by("-document__modified_at").values_list("plain_text", flat=True))
    for text in qs.iterator():
        if total + len(text) > MAX_PERSONAL_CORPUS_CHARS:
            break
        texts.append(text)
        total += len(text)
    train_personal_model(user_id, texts)
    logger.info("Personal language model updated for user %s (%s chars)", user_id, total)


@shared_task
def prune_ai_request_logs():
    from .models import AIRequestLog

    cutoff = timezone.now() - timezone.timedelta(days=settings.AI_LOG_RETENTION_DAYS)
    deleted, _ = AIRequestLog.objects.filter(created_at__lt=cutoff).delete()
    return deleted
