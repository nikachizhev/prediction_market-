from django.core.management.base import BaseCommand, CommandError

from market import feed_drafts


class Command(BaseCommand):
    help = ("Prepare a ranked edition for moderators, independent of the daily request. "
            "Makes one paid request if there are eligible stories.")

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
        self.stdout.write(f"RSS {props['rss']}, статей Google Trends {props['trends']}, видео YouTube {props['youtube']}. "
                          f"Отобрано {props['shortlist']}, вариантов {props['proposed']}. "
                          f"Черновиков: {props['offered']}, отброшено: {props['dropped']}.")
