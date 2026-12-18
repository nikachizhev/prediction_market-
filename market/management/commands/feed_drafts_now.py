from django.core.management.base import BaseCommand, CommandError

from market import feed_drafts


class Command(BaseCommand):
    help = ("Ask the model for feed drafts right now (spec E9.6) and send them to the moderators, "
            "on top of the daily request. Costs one model request with web search (~$0.05).")

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=10, help=f"drafts to keep, 1..{feed_drafts.MANUAL_MAX}")

    def handle(self, *args, count: int, **options):
        if not 1 <= count <= feed_drafts.MANUAL_MAX:
            raise CommandError(f"--count — от 1 до {feed_drafts.MANUAL_MAX}")
        try:
            props = feed_drafts.run_now(count)
        except feed_drafts.NoAnswer:
            raise CommandError("Черновики выключены: нужны FEED_DRAFTS_ENABLED=1 и AI_RESOLVE_API_KEY.") from None
        if props.get("result") != "ok":
            raise CommandError(f"Модель не дала годного ответа: {props.get('reason')}")
        self.stdout.write(f"Черновиков: {props['offered']}, отброшено: {props['dropped']}; "
                          f"трендов Google: {props['trends']}, YouTube: {props['youtube']}. "
                          "Бот модерации пришлёт их в течение минуты.")
