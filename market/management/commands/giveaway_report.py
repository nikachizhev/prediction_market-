"""Giveaway review and draw (decided 18.12.2026). Read-only: changes nothing.

  giveaway_report            everyone with tickets or a playing friend: names, Telegram IDs, signs of farms (team only)
  giveaway_report --public   the numbered list without names, to publish before the draw
  giveaway_report --pick N   who holds ticket N; the draw is random.org on a screen recording

Signs of a farm: friends registered minutes apart, friends betting mostly on the inviter's own markets, a very
new Telegram account (the larger the Telegram ID, the newer the account). Disqualify by trader id in
GIVEAWAY_DISQUALIFIED in the server's .env and run the report again before publishing.
"""
from collections import defaultdict
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models.functions import Coalesce
from django.utils import timezone

from market import giveaway
from market.giveaway import MSK
from market.models import Trade, Trader

BURST = timedelta(minutes=10)


class Command(BaseCommand):
    help = "Giveaway tickets: a review table, the public list (--public) or the holder of a ticket (--pick)."

    def add_arguments(self, parser):
        parser.add_argument("--public", action="store_true", help="numbered list without names, to publish")
        parser.add_argument("--pick", type=int, nargs="+", metavar="TICKET", help="who holds these ticket numbers")

    def handle(self, *args, public=False, pick=None, **options):
        if giveaway.window() is None:
            raise CommandError("Розыгрыш выключен: задайте GIVEAWAY_STARTS_AT и GIVEAWAY_ENDS_AT.")
        table = giveaway.standings()
        rows = giveaway.ticket_list(table)
        total = rows[-1][3] if rows else 0
        if pick:
            self._pick(pick, rows, total)
        elif public:
            self._public(rows, total)
        else:
            self._review(table, rows, total)

    def _public(self, rows, total):
        start, end = giveaway.window()
        self.stdout.write(f"Розыгрыш: {', '.join(settings.GIVEAWAY_PRIZES)}. Билеты за "
                          f"{timezone.localtime(start, MSK):%d.%m}–{timezone.localtime(end, MSK):%d.%m %H:%M} МСК.")
        self.stdout.write(f"Участников: {len(rows)}, всего билетов: {total}.")
        for number, s, first, last in rows:
            span = f"билет {first}" if first == last else f"билеты {first}–{last}"
            self.stdout.write(f"№{number} — {s.tickets} ({span})")

    def _pick(self, tickets, rows, total):
        people = {t.pk: t for t in Trader.objects.filter(pk__in=[s.trader_id for _, s, _, _ in rows])}
        for ticket in tickets:
            found = giveaway.holder(ticket, rows)
            if found is None:
                self.stdout.write(f"Билет {ticket}: такого нет, всего билетов {total}.")
                continue
            number, s = found
            t = people[s.trader_id]
            self.stdout.write(f"Билет {ticket}: №{number} — {t.display_name} (участник {t.pk}, "
                              f"Telegram ID {t.telegram_chat_id}, билетов {s.tickets}).")

    def _review(self, table, rows, total):
        start, end = giveaway.window()
        number_of = {s.trader_id: n for n, s, _, _ in rows}
        people = {t.pk: t for t in Trader.objects.filter(pk__in=list(table))}
        friends = defaultdict(list)
        for pk, inviter, joined in (Trader.objects.filter(referred_by__isnull=False, created_at__gte=start,
                                                          created_at__lt=end)
                                    .values_list("pk", "referred_by_id", "created_at")):
            if pk != inviter:
                friends[inviter].append((pk, joined))
        on_author, by_friends = defaultdict(int), defaultdict(int)
        friend_of = {pk: inviter for inviter, items in friends.items() for pk, _ in items}
        for trader_id, author in (Trade.objects.filter(trader_id__in=list(friend_of), shares__gt=0,
                                                       cost__gte=settings.GIVEAWAY_MIN_STAKE,
                                                       created_at__gte=start, created_at__lt=end)
                                  .exclude(question__group__kind="chat")
                                  .annotate(author=Coalesce("question__parent__creator_id", "question__creator_id"))
                                  .values_list("trader_id", "author")):
            inviter = friend_of[trader_id]
            by_friends[inviter] += 1
            on_author[inviter] += author == inviter

        self.stdout.write(f"Участников с билетами: {len(rows)}, всего билетов: {total}. "
                          "Чем больше Telegram ID, тем новее аккаунт.")
        order = sorted(table.values(), key=lambda s: (-s.tickets, -s.friends, s.trader_id))
        for s in order:
            if not s.tickets and not s.friends and not s.plays:
                continue
            t = people.get(s.trader_id)
            if t is None:
                continue
            flags = []
            if s.excluded:
                flags.append("команда")
            if s.disqualified:
                flags.append("дисквалифицирован")
            if not s.plays:
                flags.append(f"не играет: {s.forecasts} прогнозов в {len(s.markets)} рынках")
            joined = sorted(j for _, j in friends.get(s.trader_id, []))
            burst = sum(1 for i, j in enumerate(joined)
                        if (i and j - joined[i - 1] <= BURST) or (i + 1 < len(joined) and joined[i + 1] - j <= BURST))
            if burst:
                flags.append(f"друзья подряд: {burst}")
            if by_friends.get(s.trader_id):
                share = round(100 * on_author[s.trader_id] / by_friends[s.trader_id])
                if share >= 50:
                    flags.append(f"друзья ставят на автора: {share}%")
            number = number_of.get(s.trader_id)
            created = timezone.localtime(t.created_at, MSK).strftime("%d.%m %H:%M") if t.created_at else "?"
            self.stdout.write(
                f"{'№' + str(number) if number else '—'} | {t.display_name} | участник {t.pk} | "
                f"TG {t.telegram_chat_id} | с {created} | прогнозов {s.forecasts} в {len(s.markets)} рынках, "
                f"дней {len(s.days)} | друзей {s.friends} | рынков 5+ {s.big_markets} | билетов {s.tickets}"
                + (f" | {'; '.join(flags)}" if flags else ""))
