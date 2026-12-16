from celery import shared_task

from .models import DocumentMaster
from .services import prune_versions


@shared_task
def prune_old_versions():
    total = 0
    for doc in DocumentMaster.objects.only("id").iterator():
        total += prune_versions(doc)
    return total
