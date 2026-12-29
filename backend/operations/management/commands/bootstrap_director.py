from getpass import getpass
from django.core.management.base import BaseCommand, CommandError
from operations.stage24_auth import bootstrap_director
from operations.stage24_http import Problem


class Command(BaseCommand):
    help = "Create the first business director, offline, with an interactive password prompt."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--display-name", default="")

    def handle(self, *args, **options):
        password = getpass("Director password: ")
        if password != getpass("Confirm password: "):
            raise CommandError("Passwords do not match.")
        try:
            user = bootstrap_director(options["username"],options["display_name"],password)
        except Problem as e:
            raise CommandError(e.message + (" " + str(e.errors) if e.errors else "")) from None
        self.stdout.write(self.style.SUCCESS(f"Director created: {user.username}"))
