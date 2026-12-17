import logging
import time
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from market import ai_resolution, chat_auto_markets, feed_drafts
from market.premoderation import process_challenges, process_queue


log = logging.getLogger(__name__)


def feed_drafts_step() -> int | str:
    """Once a day the feed drafts (spec E9.6); a failure here never stops premoderation."""
    try:
        return feed_drafts.tick()
    except Exception:  # noqa: BLE001 - the worker loop must survive any error of this step
        log.exception("Feed drafts step failed")
        return "error"


def chat_markets_step() -> int | str:
    try:
        return chat_auto_markets.tick()
    except Exception:
        log.exception("Chat auto-markets step failed")
        return "error"


class Command(BaseCommand):
    help = "Check queued market content before publication (separate lightweight worker)."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        try:
            while True:
                close_old_connections()
                self.stdout.write(f"Checked: {process_queue()}, challenges: {process_challenges()}, "
                                  f"AI outcomes: {ai_resolution.process_queue()}, feed drafts: {feed_drafts_step()}, "
                                  f"chat auto-markets: {chat_markets_step()}")
                if options["once"]:
                    return
                time.sleep(10)
        except KeyboardInterrupt:
            pass
