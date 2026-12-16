"""Create the first administrator from environment variables (idempotent).

Used by the container entrypoint so a fresh offline installation has an account to sign in with:
    ADMIN_USERNAME, ADMIN_PASSWORD, ADMIN_EMAIL (optional)
An existing user is never modified, except that --reset-password updates the password.
"""
import os

from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import UserMaster


class Command(BaseCommand):
    help = "Create an administrator account from ADMIN_USERNAME / ADMIN_PASSWORD if it does not exist."

    def add_arguments(self, parser):
        parser.add_argument("--username", default=os.environ.get("ADMIN_USERNAME", ""))
        parser.add_argument("--password", default=os.environ.get("ADMIN_PASSWORD", ""))
        parser.add_argument("--email", default=os.environ.get("ADMIN_EMAIL", ""))
        parser.add_argument("--reset-password", action="store_true", help="Update the password of an existing account.")

    def handle(self, *args, **opts):
        username, password = opts["username"].strip(), opts["password"]
        if not username:
            self.stdout.write("ADMIN_USERNAME not set; skipping administrator creation.")
            return
        user = UserMaster.objects.filter(username__iexact=username).first()
        if user:
            if opts["reset_password"]:
                if not password:
                    raise CommandError("A password is required with --reset-password.")
                user.set_password(password)
                user.save(update_fields=["password"])
                self.stdout.write(self.style.SUCCESS(f"Password updated for {username}."))
            else:
                self.stdout.write(f"User {username} already exists.")
            return
        if not password or len(password) < 10:
            raise CommandError("ADMIN_PASSWORD must be set and at least 10 characters long.")
        UserMaster.objects.create_superuser(username=username, email=opts["email"], password=password,
                                            role=UserMaster.Role.ADMINISTRATOR)
        self.stdout.write(self.style.SUCCESS(f"Administrator {username} created."))
