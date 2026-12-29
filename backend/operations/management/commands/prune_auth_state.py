from datetime import timedelta
from django.core.management.base import BaseCommand
from django.utils import timezone
from django.core.management import call_command
from operations.models import LoginRateBucket


class Command(BaseCommand):
    help = "Remove expired rate buckets and Django sessions, not business history or lease anchors."
    def handle(self, *args, **options):
        n,_=LoginRateBucket.objects.filter(window_start__lt=timezone.now()-timedelta(days=1)).delete()
        call_command("clearsessions")
        self.stdout.write(f"Removed {n} old throttle buckets.")
