import logging
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from sources.news import enrich_news, sync_news


class Command(BaseCommand):
    help = "Import RSS/Atom news and create prediction markets; --loop SECONDS enables continuous operation."

    def add_arguments(self, parser):
        parser.add_argument("--loop", type=int, default=0, metavar="SECONDS")
        parser.add_argument("--enrich", action="store_true", help="Also generate AI Zen summaries and tags.")

    def handle(self, *args, **opts):
        interval = opts["loop"]
        if interval < 0:
            raise CommandError("--loop must be non-negative")
        try:
            while True:
                close_old_connections()
                try:
                    stats = sync_news()
                    if opts["enrich"]:
                        stats["enriched"] = enrich_news()
                    self.stdout.write(str(stats))
                except Exception:
                    if not interval:
                        raise
                    logging.getLogger(__name__).exception("News sync failed")
                if not interval:
                    return
                time.sleep(interval)
        except KeyboardInterrupt:
            return
