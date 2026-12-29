import time
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from operations.stage26_outbox import publish_one,sweep

class Command(BaseCommand):
    help="Publish committed invalidations and expire abandoned work. Run as a separate process."
    def add_arguments(self,parser):
        parser.add_argument("--once",action="store_true",help="Sweep and drain up to 100 currently due events then exit.")
    def handle(self,*args,**options):
        next_sweep=0
        if not options["once"]:self.stdout.write("Collaboration dispatcher started.")
        while True:
            close_old_connections()
            try:
                if time.monotonic()>=next_sweep:
                    sweep();next_sweep=time.monotonic()+5
                done=0
                for _ in range(100):
                    r=publish_one()
                    if r is None:break
                    if not r:break  # bounded retry on Redis outage
                    done+=1
                if options["once"]:
                    self.stdout.write(f"Published {done} event(s).");return
                if done<100:time.sleep(.35 if done else .75)
            except KeyboardInterrupt:return
            except Exception:
                if options["once"]:raise
                self.stderr.write("Collaboration dispatcher unavailable; retrying.")
                time.sleep(2)
