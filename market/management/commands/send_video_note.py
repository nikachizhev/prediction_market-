"""Post a square MP4 as a round video («кружок») to a channel or chat from the bot (Bot API sendVideoNote).

Telegram apps record round videos only from the camera; a prepared file goes round only through a bot. The bot must
be an admin of the channel allowed to post. Run where the production bot token is — on the server:

    manage.py send_video_note --chat @channel --file /tmp/circle.mp4

Nothing is sent without --chat and --file; --dry-run only checks the file.
"""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from market import telegram

MAX_BYTES = 20 * 1024 * 1024    # a short loop is a few MB; anything bigger is likely the wrong file
MAX_SECONDS = 60                # Telegram's limit for a video note


def chat_id(value: str) -> int | str:
    """`@channel` stays a username; `-100…` or digits become a numeric chat id."""
    value = value.strip()
    if value.lstrip("-").isdigit():
        return int(value)
    if not value.startswith("@") or len(value) < 2:
        raise CommandError("--chat — @имя_канала или числовой ID чата.")
    return value


class Command(BaseCommand):
    help = "Post a square MP4 as a round video note to a channel or chat; the bot must be an admin there."

    def add_arguments(self, parser):
        parser.add_argument("--chat", required=True, help="@channel or a numeric chat id")
        parser.add_argument("--file", required=True, help="square H.264 MP4, up to 60 s")
        parser.add_argument("--length", type=int, default=640, help="the video's side in pixels (default 640)")
        parser.add_argument("--duration", type=int, help="seconds, if known")
        parser.add_argument("--silent", action="store_true", help="post without a notification")
        parser.add_argument("--dry-run", action="store_true", help="check the file, send nothing")

    def handle(self, *args, chat, file, length, duration=None, silent=False, dry_run=False, **options):
        target = chat_id(chat)
        path = Path(file)
        if not path.is_file():
            raise CommandError(f"Нет файла {path}.")
        if path.suffix.lower() != ".mp4":
            raise CommandError("Нужен MP4 (H.264): другие форматы Telegram кружком не покажет.")
        size = path.stat().st_size
        if size > MAX_BYTES:
            raise CommandError(f"Файл {size // (1024 * 1024)} МБ — больше {MAX_BYTES // (1024 * 1024)} МБ для кружка.")
        if duration is not None and not 1 <= duration <= MAX_SECONDS:
            raise CommandError(f"Кружок — от 1 до {MAX_SECONDS} секунд.")
        if dry_run:
            self.stdout.write(f"Пробный запуск: {path.name}, {size // 1024} КБ → {target}. Ничего не отправлено.")
            return
        extra = {"length": length, "disable_notification": silent}
        if duration:
            extra["duration"] = duration
        try:
            message = telegram.upload("sendVideoNote", {"video_note": (path.name, path.read_bytes(), "video/mp4")},
                                      chat_id=target, **extra)
        except telegram.TelegramError as exc:
            hint = " Бот должен быть админом канала с правом публиковать сообщения." if exc.status in (400, 403) else ""
            raise CommandError(f"{exc}{hint}") from None
        self.stdout.write(f"Кружок опубликован в {target}, сообщение {(message or {}).get('message_id')}.")
