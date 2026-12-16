"""Load demonstration users and sample documents (for evaluation and testing only).

    python manage.py seed_demo [--password Demo-Passw0rd!]

Creates `demo_admin` (Administrator) and `demo_user` (Normal User) if they do not exist and gives each user the
sample documents from backend/samples/*.html. Running it again does not duplicate anything.
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.accounts.models import UserMaster
from apps.documents.models import DocumentMaster, DocumentSharing
from apps.documents.services import create_document

SAMPLES_DIR = Path(settings.BASE_DIR) / "samples"


def sample_documents() -> list[tuple[str, str]]:
    docs = []
    for path in sorted(SAMPLES_DIR.glob("*.html")):
        title = path.stem.split("-", 1)[-1].replace("-", " ").capitalize()
        docs.append((title, path.read_text(encoding="utf-8")))
    return docs


class Command(BaseCommand):
    help = "Create demo users and sample documents."

    def add_arguments(self, parser):
        parser.add_argument("--password", default="Demo-Passw0rd!", help="Password for the demo accounts.")

    @transaction.atomic
    def handle(self, *args, **opts):
        accounts = [
            ("demo_admin", UserMaster.Role.ADMINISTRATOR, "Demo", "Administrator", "Administration"),
            ("demo_user", UserMaster.Role.USER, "Demo", "User", "Planning"),
        ]
        users = []
        for username, role, first, last, dept in accounts:
            user = UserMaster.objects.filter(username=username).first()
            if not user:
                user = UserMaster(username=username, role=role, first_name=first, last_name=last, department=dept)
                user.set_password(opts["password"])
                user.save()
                self.stdout.write(self.style.SUCCESS(f"Created {username} ({role})"))
            users.append(user)
        for user in users:
            for title, html in sample_documents():
                if not DocumentMaster.objects.filter(created_by=user, name=title).exists():
                    create_document(user, title, html)
                    self.stdout.write(f"  {user.username}: {title}")
        # Share one document so the "Shared with me" view has content.
        memo = DocumentMaster.objects.filter(created_by=users[0], name__icontains="memo").first()
        if memo:
            DocumentSharing.objects.get_or_create(document=memo, shared_with=users[1],
                                                  defaults={"permission": "edit", "shared_by": users[0]})
        self.stdout.write(self.style.SUCCESS("Demo data ready."))
