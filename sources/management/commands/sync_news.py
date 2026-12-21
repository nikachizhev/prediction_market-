from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from market import feed_drafts
from sources import news, news_drafts, news_inputs, news_interest


class Command(BaseCommand):
    help = "Rank RSS, Google Trends and YouTube for moderators. --preview skips AI and all writes."

    def add_arguments(self, parser):
        parser.add_argument("--preview", action="store_true")
        parser.add_argument("--with-history", action="store_true",
                            help="Use recent drafts and public feed statistics in the read-only preview.")
        parser.add_argument("--count", type=int, default=news_drafts.MAX_DRAFTS,
                            choices=range(1, news_drafts.MAX_DRAFTS + 1),
                            help="Maximum drafts per run (default: %(default)s).")

    def handle(self, *args, preview, count, with_history, **options):
        if with_history and not preview:
            raise CommandError("--with-history применяется только вместе с --preview.")
        if not preview and not feed_drafts.enabled():
            raise CommandError("Нужны FEED_DRAFTS_ENABLED=1 и ключ AI_RESOLVE_API_KEY или LLM_API_KEY.")
        stories = news_inputs.collect(timezone.now())
        if preview:
            now = timezone.now()
            selected = (news_drafts.candidates(stories, now) if with_history else news.shortlist(stories, now=now))
            counts = news_drafts.source_counts(stories)
            self.stdout.write(f"За сутки прошло фильтры {len(stories)}, в подборке {len(selected)}. "
                              f"RSS {counts['rss']}, Google Trends {counts['trends']}, YouTube {counts['youtube']}.")
            if not with_history:
                self.stdout.write("Без истории. Оценка аудитории 8/15. Для полной оценки добавьте --with-history.")
            for story in selected:
                stamp = story.published.astimezone(feed_drafts.MSK).strftime("%d.%m %H:%M")
                self.stdout.write(f"{story.interest['total']}/100  {stamp} МСК  {story.origin}  {story.publisher}  {story.title}\n"
                                  f"  {news_interest.describe(story.interest)}\n  {story.url}")
            return
        try:
            stats = news_drafts.generate(stories, count)
        except feed_drafts.NoAnswer as exc:
            raise CommandError(f"Модель не вернула подборку ({exc}).") from None
        self.stdout.write(f"Новостей {stats['eligible']}, в подборке {stats['shortlist']}, "
                          f"от модели {stats['proposed']}, черновиков {stats['offered']}, "
                          f"отклонено {stats['dropped']}.")
