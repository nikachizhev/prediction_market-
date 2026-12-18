"""The team's daily numbers by hand (market/daily_digest.py). Read-only; --send also delivers them.

  daily_digest                  yesterday's numbers, printed
  daily_digest --today          today so far
  daily_digest --day 2026-12-18 any day
  ... --send                    also to everyone in MODERATION_ADMIN_IDS (the daily one still goes out as usual)
"""
from datetime import date, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from market import daily_digest


class Command(BaseCommand):
    help = "Print the team's numbers for a Moscow day; --send delivers them to the moderation bot's admins."

    def add_arguments(self, parser):
        parser.add_argument("--day", help="YYYY-MM-DD, Moscow; default — yesterday")
        parser.add_argument("--today", action="store_true", help="today so far")
        parser.add_argument("--send", action="store_true", help="also send to MODERATION_ADMIN_IDS")

    def handle(self, *args, day=None, today=False, send=False, **options):
        local_today = timezone.localtime(timezone.now(), daily_digest.MSK).date()
        if today:
            chosen = local_today
        elif day:
            try:
                chosen = date.fromisoformat(day)
            except ValueError:
                raise CommandError("--day — дата в виде ГГГГ-ММ-ДД.") from None
        else:
            chosen = local_today - timedelta(days=1)
        body = daily_digest.text(chosen, partial=chosen >= local_today)
        self.stdout.write(body)
        if send:
            if not daily_digest.enabled():
                raise CommandError("Сводка выключена или бот модерации не настроен: нужны DAILY_DIGEST_ENABLED=1, "
                                   "MODERATION_BOT_TOKEN и MODERATION_ADMIN_IDS.")
            self.stdout.write(f"\nОтправлено админам: {daily_digest.send(body)}.")
