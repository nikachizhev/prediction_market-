"""The live sticker pack of market cards by hand (market/market_stickers.py); the worker does the same on its own.

  market_stickers --dry-run          what would change, nothing sent
  market_stickers --preview /tmp/s   draw the cards of the markets into a folder, nothing sent
  market_stickers [--limit 40]       one look now: create the pack, add, redraw, remove
"""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from market import market_stickers as stickers


class Command(BaseCommand):
    help = "Bring the bot's live sticker pack of markets up to date once (or only show the plan / draw previews)."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="print the plan, send nothing")
        parser.add_argument("--preview", metavar="DIR", help="draw the cards into DIR, send nothing")
        parser.add_argument("--limit", type=int, help="changes this time (default MARKET_STICKERS_PER_RUN)")

    def handle(self, *args, dry_run=False, preview=None, limit=None, **options):
        now = timezone.now()
        if preview:
            folder = Path(preview); folder.mkdir(parents=True, exist_ok=True)
            markets = stickers.wanted(now)
            for q in markets:
                (folder / f"market-{q.pk}.png").write_bytes(stickers.card(q))
            self.stdout.write(f"Нарисовано карточек: {len(markets)} → {folder}")
            return
        link = f"https://t.me/addstickers/{stickers.pack_name()}"
        if dry_run:
            steps = stickers.plan(now)
            self.stdout.write(f"Пак {stickers.pack_name()} ({link}). Изменений: {len(steps)}. Ничего не отправлено.")
            for step in steps:
                self.stdout.write(f"  {step.op} — рынок {step.question.pk} «{step.question.title[:60]}» ({step.reason})")
            return
        if not stickers.enabled():
            raise CommandError("Пак выключен: нужны MARKET_STICKERS_ENABLED=1, MARKET_STICKERS_OWNER (Telegram ID "
                               "владельца, писавшего боту) и TELEGRAM_BOT_USERNAME.")
        done = stickers.sync(now, limit=limit)
        self.stdout.write(f"Изменений: {done['changes']}, осталось на потом: {done['left']}. Пак: {link}")
        for op in done["ops"]:
            self.stdout.write(f"  {op}")
