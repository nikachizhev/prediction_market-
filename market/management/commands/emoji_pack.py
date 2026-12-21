"""A custom emoji pack from a folder of pictures, made by the bot (Bot API createNewStickerSet) — no uploading
one by one in @Stickers.

    manage.py emoji_pack --owner <your Telegram ID> --name chutye --title "Чутьё" --dir /tmp/emoji \
        [--map /tmp/emoji/README.txt] [--emoji 🔮] [--add] [--pixel] [--dry-run]

PNG/WEBP files go in name order. Each becomes a static 100×100 emoji: other sizes are fitted onto a transparent
square (--pixel keeps hard edges). The emoji a picture stands for comes from --map, lines like
`01_orb.png — 🔮`, else --emoji. Telegram names a bot's pack `<name>_by_<bot>`; the owner must have started the
bot once. --add appends to an existing pack. Run where the production bot token is — on the server.
"""
import io
import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from PIL import Image

from market import telegram

SIZE = 100
FIRST_BATCH = 50                # createNewStickerSet takes up to 50 at once, the rest go one by one
MAX_PACK = 200                  # custom emoji per pack
NAME = re.compile(r"^[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)*$")
MAP_LINE = re.compile(r"^\s*(\S+\.(?:png|webp))\s*[—–-]\s*(\S+)")


def fit(path: Path, pixel: bool) -> bytes:
    """The picture as a 100×100 PNG: scaled to fit, centred on transparency."""
    img = Image.open(path).convert("RGBA")
    if img.size != (SIZE, SIZE):
        scale = SIZE / max(img.size)
        size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
        img = img.resize(size, Image.NEAREST if pixel else Image.LANCZOS)
        square = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
        square.alpha_composite(img, ((SIZE - size[0]) // 2, (SIZE - size[1]) // 2))
        img = square
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def read_map(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    if not path.is_file():
        raise CommandError(f"Нет файла {path}.")
    pairs = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = MAP_LINE.match(line)
        if m:
            pairs[m.group(1)] = m.group(2)
    return pairs


def sticker(field: str, emoji: str) -> dict:
    return {"sticker": f"attach://{field}", "format": "static", "emoji_list": [emoji]}


class Command(BaseCommand):
    help = "Make a custom emoji pack from a folder of pictures through the bot, or add them to the bot's pack."

    def add_arguments(self, parser):
        parser.add_argument("--owner", type=int, required=True, help="Telegram ID of the pack's owner")
        parser.add_argument("--name", required=True, help="short name: Latin letters, digits, single underscores")
        parser.add_argument("--title", help="pack title (default: the name)")
        parser.add_argument("--dir", required=True, help="folder with PNG/WEBP pictures, taken in name order")
        parser.add_argument("--map", help="file with lines «picture.png — emoji»")
        parser.add_argument("--emoji", default="🔮", help="emoji for pictures not in --map")
        parser.add_argument("--add", action="store_true", help="append to an existing pack")
        parser.add_argument("--pixel", action="store_true", help="resize without smoothing (pixel art)")
        parser.add_argument("--dry-run", action="store_true", help="check and print, send nothing")

    def handle(self, *args, owner, name, title=None, dir, map=None, emoji="🔮", add=False, pixel=False,
               dry_run=False, **options):
        bot = (settings.TELEGRAM_BOT_USERNAME or "").lstrip("@")
        if not bot:
            raise CommandError("Не задан TELEGRAM_BOT_USERNAME: имя пака бота кончается на _by_<бот>.")
        base = name[: -len(f"_by_{bot}")] if name.lower().endswith(f"_by_{bot}".lower()) else name
        if not NAME.match(base):
            raise CommandError("--name — латиница, цифры и одиночные подчёркивания, первая — буква.")
        full = f"{base}_by_{bot}"
        if len(full) > 64:
            raise CommandError(f"Имя «{full}» длиннее 64 символов.")
        folder = Path(dir)
        if not folder.is_dir():
            raise CommandError(f"Нет папки {folder}.")
        files = sorted(p for p in folder.iterdir() if p.suffix.lower() in (".png", ".webp"))
        if not files:
            raise CommandError(f"В {folder} нет PNG или WEBP.")
        if len(files) > MAX_PACK:
            raise CommandError(f"Картинок {len(files)}, а в паке помещается {MAX_PACK}.")
        emojis = read_map(Path(map) if map else None)
        items = [(p, emojis.get(p.name, emoji), fit(p, pixel)) for p in files]

        exists = True
        try:
            telegram.api("getStickerSet", name=full)
        except telegram.TelegramError:
            exists = False
        if exists and not add:
            raise CommandError(f"Пак {full} уже есть: добавить картинки в него — с --add.")
        if add and not exists:
            raise CommandError(f"Пака {full} нет: создайте его без --add.")

        link = f"https://t.me/addemoji/{full}"
        if dry_run:
            what = "добавилось бы в" if add else "создался бы пак"
            self.stdout.write(f"Пробный запуск: {len(items)} эмодзи — {what} {full} ({link}). Ничего не отправлено.")
            for p, e, _ in items:
                self.stdout.write(f"  {p.name} — {e}")
            return

        try:
            rest = items
            if not add:
                first, rest = items[:FIRST_BATCH], items[FIRST_BATCH:]
                files_part = {f"e{i}": (p.with_suffix(".png").name, data, "image/png") for i, (p, _, data) in enumerate(first)}
                telegram.upload("createNewStickerSet", files_part, user_id=owner, name=full, title=title or base,
                                sticker_type="custom_emoji",
                                stickers=[sticker(f"e{i}", e) for i, (_, e, _) in enumerate(first)])
            for p, e, data in rest:
                telegram.upload("addStickerToSet", {"e0": (p.with_suffix(".png").name, data, "image/png")},
                                user_id=owner, name=full, sticker=sticker("e0", e))
        except telegram.TelegramError as exc:
            raise CommandError(f"{exc} Владелец пака должен хотя бы раз написать боту; имя — не занято.") from None
        self.stdout.write(f"Готово: {len(items)} эмодзи в {full}. Ссылка: {link}")
