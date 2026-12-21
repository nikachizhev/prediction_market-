"""The live sticker pack of market cards: a sticker per open public-feed market, redrawn when its price moves.

The bot owns the pack `<MARKET_STICKERS_NAME>_by_<bot>` (owner — MARKET_STICKERS_OWNER). `run_premoderation` calls
`tick` every few seconds; it looks every MARKET_STICKERS_EVERY_MINUTES and makes at most MARKET_STICKERS_PER_RUN
changes: Telegram limits how fast sticker sets change. A sent sticker stays a snapshot of its moment; the pack
itself shows the current prices. Only public data: the question, the price and its week.

Changes, in order: settled markets turn into an outcome card, then leave after MARKET_STICKERS_RESULT_HOURS;
cancelled or hidden ones leave at once; new markets join; live ones are redrawn after a move of
MARKET_STICKERS_MIN_MOVE points or every MARKET_STICKERS_REFRESH_HOURS.
"""
from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.db.models import Count
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont

from . import telegram
from .access import visible_questions
from .models import CATEGORIES, MarketSticker, Question

log = logging.getLogger(__name__)
SIZE = 512
EMOJI = "🔮"
CATEGORY_LABELS = dict(CATEGORIES)
_last_look: datetime | None = None


# ---------- drawing ----------

def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    import matplotlib
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(str(Path(matplotlib.__file__).parent / "mpl-data" / "fonts" / "ttf" / name), size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int, lines: int) -> list[str]:
    out, line = [], ""
    for word in text.split():
        candidate = f"{line} {word}".strip()
        if draw.textlength(candidate, font=font) <= width or not line:
            line = candidate
        else:
            out.append(line); line = word
    if line:
        out.append(line)
    if len(out) > lines:
        out = out[:lines]
        while out[-1] and draw.textlength(out[-1] + "…", font=font) > width:
            out[-1] = out[-1][:-1]
        out[-1] = out[-1].rstrip() + "…"
    return out


def render(question_text: str, category: str, prob: float, week: list[float], delta: float,
           result: str = "") -> bytes:
    """A 512×512 PNG card on a transparent square, in the bot avatar's night violet."""
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([6, 6, SIZE - 7, SIZE - 7], radius=56, fill=(28, 23, 48, 255), outline=(150, 140, 205, 255),
                        width=4)
    d.text((40, 34), CATEGORY_LABELS.get(category, category or "").upper(), font=_font(24), fill=(170, 160, 215))
    title_font = _font(34)
    for i, line in enumerate(_wrap(d, question_text, title_font, SIZE - 80, 3)):
        d.text((40, 74 + i * 42), line, font=title_font, fill=(255, 241, 220))

    if result:
        label, fill = {"yes": ("ИТОГ: ДА", (31, 111, 214)), "no": ("ИТОГ: НЕТ", (194, 65, 12))}.get(
            result, ("ОТМЕНЁН", (90, 80, 120)))
        d.rounded_rectangle([40, 232, SIZE - 40, 352], radius=28, fill=fill)
        font = _font(58)
        w = d.textlength(label, font=font)
        d.text(((SIZE - w) / 2, 258), label, font=font, fill=(255, 255, 255))
        d.text((40, 382), f"перед итогом ДА было {round(prob * 100)}%", font=_font(24, bold=False), fill=(200, 192, 230))
    else:
        pct = f"{round(prob * 100)}%"
        big = _font(104)
        d.text((36, 200), pct, font=big, fill=(255, 241, 220))
        d.text((44 + d.textlength(pct, font=big), 250), "ДА", font=_font(40), fill=(125, 176, 255))
        points = round(delta)
        trend = "без изменений за сутки" if points == 0 else f"{'▲' if points > 0 else '▼'} {abs(points)} за сутки"
        d.text((40, 322), trend, font=_font(24, bold=False),
               fill=(125, 176, 255) if points > 0 else (255, 158, 107) if points < 0 else (170, 160, 215))
        # the week: a line with a soft fill, the 50% level dotted
        x0, x1, y0, y1 = 40, SIZE - 40, 366, 446
        for x in range(x0, x1, 12):
            d.line([x, (y0 + y1) / 2, x + 5, (y0 + y1) / 2], fill=(90, 80, 130), width=2)
        if len(week) >= 2:
            pts = [(x0 + (x1 - x0) * i / (len(week) - 1), y1 - (y1 - y0) * max(0.0, min(1.0, p)))
                   for i, p in enumerate(week)]
            d.polygon(pts + [(x1, y1), (x0, y1)], fill=(31, 111, 214, 70))
            d.line(pts, fill=(125, 176, 255), width=5, joint="curve")
            d.ellipse([pts[-1][0] - 8, pts[-1][1] - 8, pts[-1][0] + 8, pts[-1][1] + 8], fill=(242, 182, 50))
    bot = (settings.TELEGRAM_BOT_USERNAME or "").lstrip("@")
    if bot:
        d.text((40, 462), f"@{bot}", font=_font(22, bold=False), fill=(150, 140, 205))
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


def card(question: Question, result: str = "") -> bytes:
    from .charts import week_series
    week, delta = week_series(question)
    return render(question.title, question.category, question.prob, week, delta, result)


# ---------- what should be in the pack ----------

def pack_name() -> str:
    return f"{settings.MARKET_STICKERS_NAME}_by_{(settings.TELEGRAM_BOT_USERNAME or '').lstrip('@')}"


def pack_title() -> str:
    return f"Рынки Чутья · @{(settings.TELEGRAM_BOT_USERNAME or '').lstrip('@')}"[:64]


def enabled() -> bool:
    return bool(settings.MARKET_STICKERS_ENABLED and settings.MARKET_STICKERS_OWNER and settings.TELEGRAM_BOT_USERNAME)


def wanted(now: datetime) -> list[Question]:
    """Open binary markets of the public feed anyone may bet on, the most popular first."""
    from django.db.models import Q
    qs = (visible_questions().filter(kind=Question.Kind.LMSR, parent__isnull=True, hidden_at__isnull=True,
                                     status=Question.Status.OPEN, submarkets__isnull=True)
          .exclude(group__kind="chat").filter(Q(deadline__isnull=True) | Q(deadline__gt=now))
          .annotate(people=Count("trades__trader", distinct=True)).order_by("-people", "-created_at", "-pk"))
    return list(qs[: settings.MARKET_STICKERS_MAX])


def _keywords(title: str) -> list[str]:
    words, total = [], 0
    for w in re.findall(r"[\w-]{4,}", title.lower()):
        if w in words or total + len(w) > 60 or len(words) >= 5:
            continue
        words.append(w); total += len(w)
    return words


@dataclass
class Step:
    op: str                    # create, add, replace, result, delete
    question: Question
    row: MarketSticker | None = None
    reason: str = ""


def plan(now: datetime) -> list[Step]:
    """Everything that differs between the pack and the markets, most urgent first (no limit applied)."""
    live = {q.pk: q for q in wanted(now)}
    rows = list(MarketSticker.objects.select_related("question"))
    steps: list[Step] = []
    for row in rows:
        q = row.question
        if q.pk in live:
            continue
        if row.result:
            if now - row.drawn_at >= timedelta(hours=settings.MARKET_STICKERS_RESULT_HOURS):
                steps.append(Step("delete", q, row, "итог показан"))
        elif q.status == Question.Status.RESOLVED and q.outcome in ("yes", "no"):
            steps.append(Step("result", q, row, f"итог {q.outcome}"))
        elif (q.status in (Question.Status.OPEN, Question.Status.CLOSED) and q.hidden_at is None
              and q.publication_state == Question.Publication.APPROVED):
            if q.status == Question.Status.CLOSED or (q.deadline and q.deadline <= now):
                continue                               # waiting for the outcome: the last price stays
            steps.append(Step("delete", q, row, "выпал из топа"))
        else:
            steps.append(Step("delete", q, row, "отменён или скрыт"))
    have = {row.question_id: row for row in rows}
    for q in live.values():
        row = have.get(q.pk)
        if row is None:
            steps.append(Step("add", q, None, "новый рынок"))
        elif row.result:
            continue
        elif abs(q.prob - row.prob) * 100 >= settings.MARKET_STICKERS_MIN_MOVE:
            steps.append(Step("replace", q, row, f"{round(row.prob * 100)}% → {round(q.prob * 100)}%"))
        elif now - row.drawn_at >= timedelta(hours=settings.MARKET_STICKERS_REFRESH_HOURS):
            steps.append(Step("replace", q, row, "свежий график"))
    return steps


# ---------- Telegram ----------

def _pack() -> list[dict] | None:
    try:
        return telegram.api("getStickerSet", name=pack_name()).get("stickers", [])
    except telegram.TelegramError as exc:
        if exc.status == 400:
            return None
        raise


def _input(question: Question, field: str) -> dict:
    return {"sticker": f"attach://{field}", "format": "static", "emoji_list": [EMOJI],
            "keywords": _keywords(question.title)}


def _remember(question: Question, sticker: dict, result: str, now: datetime) -> None:
    MarketSticker.objects.update_or_create(question=question, defaults={
        "file_id": sticker["file_id"], "file_unique_id": sticker["file_unique_id"], "prob": question.prob,
        "result": result, "drawn_at": now})


def apply(step: Step, now: datetime, pack: list[dict] | None) -> list[dict] | None:
    """Do one step; returns the pack as it is afterwards (re-read, to learn the new sticker's file)."""
    owner, name = settings.MARKET_STICKERS_OWNER, pack_name()
    q = step.question
    if step.op == "delete":
        if pack is not None and len(pack) <= 1:
            log.info("market stickers: the last sticker stays, a pack cannot be empty")
            return pack
        if pack is not None and any(s["file_unique_id"] == step.row.file_unique_id for s in pack):
            telegram.api("deleteStickerFromSet", sticker=step.row.file_id)
        step.row.delete()
        return _pack()
    result = q.outcome if step.op == "result" else ""
    png = card(q, result)
    files = {"s0": (f"market-{q.pk}.png", png, "image/png")}
    if step.op in ("add", "create") and pack is None:
        telegram.upload("createNewStickerSet", files, user_id=owner, name=name, title=pack_title(),
                        sticker_type="regular", stickers=[_input(q, "s0")])
        pack = _pack() or []
        _remember(q, pack[-1], result, now)
        return pack
    if step.op == "add":
        telegram.upload("addStickerToSet", files, user_id=owner, name=name, sticker=_input(q, "s0"))
        pack = _pack() or []
        _remember(q, pack[-1], result, now)
        return pack
    # replace (a price move, a fresh chart or the outcome): the new sticker takes the old one's place
    index = next((i for i, s in enumerate(pack or []) if s["file_unique_id"] == step.row.file_unique_id), None)
    if index is None:                                  # gone from the pack meanwhile
        step.row.delete()
        return apply(Step("add", q), now, pack) if step.op == "replace" else pack
    telegram.upload("replaceStickerInSet", files, user_id=owner, name=name, old_sticker=step.row.file_id,
                    sticker=_input(q, "s0"))
    pack = _pack() or []
    _remember(q, pack[index], result, now)
    return pack


def sync(now: datetime | None = None, limit: int | None = None) -> dict:
    """Bring the pack closer to the markets: at most `limit` changes. Returns what was done."""
    now = now or timezone.now()
    limit = settings.MARKET_STICKERS_PER_RUN if limit is None else limit
    pack = _pack()
    if pack is None:
        MarketSticker.objects.all().delete()           # the pack is gone (or never was): start over
    else:
        present = {s["file_unique_id"] for s in pack}
        MarketSticker.objects.exclude(file_unique_id__in=present).delete()
    done = {"changes": 0, "left": 0, "ops": []}
    steps = plan(now)
    for step in steps:
        if done["changes"] >= limit:
            break
        try:
            pack = apply(step, now, pack)
        except telegram.TelegramError as exc:
            log.warning("market stickers: %s for market %s failed: %s", step.op, step.question.pk, exc)
            if exc.status == 429:                      # flood control: wait for the next look
                break
            continue
        done["changes"] += 1
        done["ops"].append(f"{step.op} {step.question.pk}")
    done["left"] = len(steps) - done["changes"]
    return done


def tick(now: datetime | None = None) -> dict | int:
    """A step of `run_premoderation`: a look every MARKET_STICKERS_EVERY_MINUTES while the pack is on."""
    global _last_look
    now = now or timezone.now()
    if not enabled():
        return 0
    if _last_look and now - _last_look < timedelta(minutes=settings.MARKET_STICKERS_EVERY_MINUTES):
        return 0
    _last_look = now
    return sync(now)
