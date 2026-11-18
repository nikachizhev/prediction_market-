"""One message to everyone with the bot (spec E12.6, T51). Run only when the user explicitly asks for it.

The messages go through the bot outbox (`BotMessage`, kind `broadcast`): the worker sends them honouring
quiet hours, the daily cap and the quiet mode, at most BROADCAST_RATE a second.
"""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from market import bot_notifications as notices
from market.events import BROADCAST_QUEUED, log_event
from market.models import Trader

TELEGRAM_TEXT_MAX = 4096


def messages(n: int) -> str:
    return f"{n} {notices.plural(n, 'сообщение', 'сообщения', 'сообщений')}"


class Command(BaseCommand):
    help = ("Queue one bot message to everyone, except who opted out or turned the quiet mode on. "
            "A repeated --name writes to nobody twice.")

    def add_arguments(self, parser):
        parser.add_argument("--name", required=True, help="Broadcast name: Latin letters, digits, hyphens")
        parser.add_argument("--text-file", required=True, help="UTF-8 file with the approved text")
        parser.add_argument("--market", type=int, help="Open public-feed market the button leads to (else the feed)")
        parser.add_argument("--dry-run", action="store_true", help="Only print how many people would get it")
        parser.add_argument("--only", type=int, metavar="TELEGRAM_ID", help="Queue it for this one person to look at")

    def handle(self, *args, **options):
        name = options["name"]
        if not notices.valid_broadcast_name(name):
            raise CommandError("Имя рассылки — до 32 символов: латиница, цифры и дефис, без «-m<число>» в конце.")
        text = self._text(options["text_file"])
        if not settings.TELEGRAM_BOT_USERNAME:
            raise CommandError("Не задан TELEGRAM_BOT_USERNAME: ссылке кнопки нужно имя бота.")
        question = None
        if options["market"] is not None:
            question = notices.broadcast_market(options["market"])
            if question is None:
                raise CommandError(f"Рынок {options['market']} — не открытый рынок общей ленты.")
        payload = notices.broadcast_payload(name, question)
        target = f"рынок {question.pk}" if question else "лента"

        if options["only"] is not None:
            trader = Trader.objects.filter(telegram_chat_id=options["only"]).first()
            if trader is None:
                raise CommandError(f"Нет участника с Telegram ID {options['only']}.")
            if not notices.bot_allowed(trader, notices.BROADCAST_KIND):
                raise CommandError("Этот участник отказался от рассылок или включил тихий режим.")
            if options["dry_run"]:
                self.stdout.write(f"Пробный запуск «{name}»: ушло бы {messages(1)} ({target}).")
                return
            notices.queue_broadcast([trader], name, text, payload, preview=True)
            self.stdout.write(f"Рассылка «{name}» поставлена в очередь для одного участника ({target}); "
                              "придёт с ближайшим проходом воркера, в тихие часы — после 09:00.")
            return

        recipients = notices.broadcast_recipients()
        pending = notices.broadcast_pending(recipients, name)
        already = len(recipients) - len(pending)
        if options["dry_run"]:
            self.stdout.write(f"Пробный запуск «{name}»: ушло бы {messages(len(pending))} ({target}); "
                              f"уже в очереди или отправлено раньше: {already}.")
            return
        queued = notices.queue_broadcast(pending, name, text, payload)
        log_event(None, BROADCAST_QUEUED, {"name": name, "queued": queued, "market": question.pk if question else None})
        self.stdout.write(f"Рассылка «{name}»: в очереди {messages(queued)} ({target}); "
                          f"уже было раньше: {already}.")

    @staticmethod
    def _text(path: str) -> str:
        try:
            text = Path(path).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as exc:
            raise CommandError(f"Не удалось прочитать файл с текстом: {exc}") from None
        if not text:
            raise CommandError("Файл с текстом пуст.")
        if len(text) > TELEGRAM_TEXT_MAX:
            raise CommandError(f"Текст длиннее {TELEGRAM_TEXT_MAX} символов — Telegram его не примет.")
        return text
