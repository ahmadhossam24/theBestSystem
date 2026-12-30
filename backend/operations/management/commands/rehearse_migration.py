import json
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand,CommandError
from django.db import IntegrityError
from operations.stage24_http import Problem,strict_pairs,reject_constant
from operations.stage27_migration import reconcile

class Command(BaseCommand):
    help="Validate a reviewed normalized manifest in a rollback-only transaction; apply only to a confirmed disposable DEBUG database."
    def add_arguments(self,p):
        p.add_argument("manifest",type=Path)
        p.add_argument("--apply",action="store_true")
        p.add_argument("--confirm-disposable",action="store_true")
    def handle(self,*args,**o):
        if o["apply"] and (not o["confirm_disposable"] or not settings.DEBUG):
            raise CommandError("Apply is rehearsal-only: use a disposable DEBUG database and --confirm-disposable.")
        try:
            path=o["manifest"]
            if path.stat().st_size>32_000_000:raise ValueError("Manifest exceeds 32 MB.")
            data=json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=strict_pairs,parse_constant=reject_constant)
            result=reconcile(data,apply=o["apply"])
        except (ValueError,TypeError,OverflowError,Problem,IntegrityError,OSError) as e:
            # Avoid logging DB constraint details or cell contents.
            message=e.message if isinstance(e,Problem) else "Database integrity check failed; transaction rolled back." if isinstance(e,IntegrityError) else str(e)
            raise CommandError(message) from None
        self.stdout.write(json.dumps(result,indent=2,ensure_ascii=False))
