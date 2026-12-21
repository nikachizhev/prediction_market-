import logging
import time
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from market import ai_resolution, daily_digest, feed_drafts, market_stickers
from market.premoderation import process_challenges, process_queue


log = logging.getLogger(__name__)


def feed_drafts_step() -> int | str:
    """Once a day the feed drafts (spec E9.6); a failure here never stops premoderation."""
    try:
        return feed_drafts.tick()
    except Exception:  # noqa: BLE001 - the worker loop must survive any error of this step
        log.exception("Feed drafts step failed")
        return "error"


def daily_digest_step() -> int | str:
    """Once a day the team's numbers in the moderation bot; a failure here never stops premoderation."""
    try:
        return daily_digest.tick()
    except Exception:  # noqa: BLE001 - the worker loop must survive any error of this step
        log.exception("Daily digest step failed")
        return "error"


def market_stickers_step() -> int | str:
    """The live sticker pack of markets; a failure here never stops premoderation."""
    try:
        done = market_stickers.tick()
        return done["changes"] if isinstance(done, dict) else done
    except Exception:  # noqa: BLE001 - the worker loop must survive any error of this step
        log.exception("Market stickers step failed")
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
                                  f"digest: {daily_digest_step()}, stickers: {market_stickers_step()}")
                if options["once"]:
                    return
                time.sleep(10)
        except KeyboardInterrupt:
            pass
