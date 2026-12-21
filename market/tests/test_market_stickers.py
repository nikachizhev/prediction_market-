"""The live sticker pack of market cards. Telegram is a fake that keeps the pack in memory."""
import io
from datetime import timedelta
from decimal import Decimal as D
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone
from PIL import Image

from market import market_stickers as stickers, services
from market.models import Group, MarketSticker, Question, Trader
from market.telegram import TelegramError

pytestmark = pytest.mark.django_db


class FakeTelegram:
    """A sticker set as Telegram keeps it: an ordered list of stickers with file ids."""

    def __init__(self):
        self.pack, self.calls, self.n, self.fail = None, [], 0, {}

    def _new(self):
        self.n += 1
        return {"file_id": f"F{self.n}", "file_unique_id": f"U{self.n}"}

    def api(self, method, **data):
        self.calls.append((method, data))
        if method in self.fail:
            raise TelegramError("nope", status=self.fail[method])
        if method == "getStickerSet":
            if self.pack is None:
                raise TelegramError("Bad Request: STICKERSET_INVALID", status=400)
            return {"name": data["name"], "stickers": [dict(s) for s in self.pack]}
        if method == "deleteStickerFromSet":
            self.pack = [s for s in self.pack if s["file_id"] != data["sticker"]]
            return True
        raise AssertionError(method)

    def upload(self, method, files, **data):
        self.calls.append((method, data))
        if method in self.fail:
            raise TelegramError("nope", status=self.fail[method])
        assert list(files) == ["s0"] and files["s0"][2] == "image/png"
        if method == "createNewStickerSet":
            self.pack = [self._new()]
        elif method == "addStickerToSet":
            self.pack.append(self._new())
        elif method == "replaceStickerInSet":
            i = next(i for i, s in enumerate(self.pack) if s["file_id"] == data["old_sticker"])
            self.pack[i] = self._new()
        return True

    def methods(self):
        return [m for m, _ in self.calls if m != "getStickerSet"]


@pytest.fixture(autouse=True)
def config(settings):
    settings.MARKET_STICKERS_ENABLED = True
    settings.MARKET_STICKERS_OWNER = 42
    settings.MARKET_STICKERS_PER_RUN = 10
    settings.TELEGRAM_BOT_USERNAME = "PredBot"
    settings.TELEGRAM_BOT_TOKEN = "1:T"
    stickers._last_look = None


@pytest.fixture
def tg():
    fake = FakeTelegram()
    with patch("market.telegram.api", side_effect=fake.api), patch("market.telegram.upload", side_effect=fake.upload):
        yield fake


_ids = iter(range(50_000, 99_999))


def person(name="Игрок"):
    return Trader.objects.create(name=name, pseudonym=name, balance=D(5000), telegram_chat_id=next(_ids))


def market(title="Выпадет ли снег в Петербурге до Нового года?", people=0, **kw):
    fields = {"category": "fun", "publication_state": "approved", **kw}
    q = Question.objects.create(title=title, resolution_criteria="c", kind=Question.Kind.LMSR, b=144,
                                creator=person("Автор"), **fields)
    for _ in range(people):
        services.buy(person(), q, "yes", 10)
    q.refresh_from_db()
    return q


# --- the card -----------------------------------------------------------------------------------

@pytest.mark.parametrize("result", ["", "yes", "no"])
def test_a_card_is_a_512_square_with_transparent_corners(result):
    png = stickers.render("Перенесут ли экзамен по матану на после праздников, как в прошлом году?", "study",
                          0.64, [0.4, 0.5, 0.64], 3.4, result)
    img = Image.open(io.BytesIO(png))
    assert img.size == (512, 512) and img.mode == "RGBA"
    assert img.getpixel((0, 0))[3] == 0 and img.getpixel((256, 256))[3] == 255
    assert len(png) < 512 * 1024


# --- the first look -----------------------------------------------------------------------------

def test_first_look_creates_the_pack_popular_first(tg):
    quiet, busy = market("Тихий рынок про погоду"), market("Людный рынок про экзамены", people=2)
    done = stickers.sync()
    assert tg.methods() == ["createNewStickerSet", "addStickerToSet"] and done["changes"] == 2
    method, create = tg.calls[1]
    assert create["user_id"] == 42 and create["name"] == "chutye_markets_by_PredBot"
    assert create["sticker_type"] == "regular" and "@PredBot" in create["title"]
    first = create["stickers"][0]
    assert first["format"] == "static" and first["emoji_list"] == ["🔮"] and "экзамены" in first["keywords"]
    rows = {r.question_id: r for r in MarketSticker.objects.all()}
    assert rows[busy.pk].file_id == "F1" and rows[quiet.pk].file_id == "F2"
    assert rows[busy.pk].prob == pytest.approx(busy.prob) and rows[busy.pk].result == ""


def test_chat_multi_choice_hidden_and_unapproved_markets_stay_out(tg):
    group = Group.objects.create(name="Чат", kind="chat", telegram_chat_id=-1, code="c1", bot_active=True)
    market("В чате", group=group)
    root = market("С вариантами")
    Question.objects.create(title="Вариант", resolution_criteria="c", kind=Question.Kind.LMSR, b=144, parent=root,
                            publication_state="approved")
    market("Скрытый", hidden_at=timezone.now())
    review = market("На проверке")                       # with premoderation off a new market is approved on save
    Question.objects.filter(pk=review.pk).update(publication_state="review")
    shown = market("Обычный")
    assert [q.pk for q in stickers.wanted(timezone.now())] == [shown.pk]


# --- keeping it current --------------------------------------------------------------------------

def test_a_move_of_a_point_redraws_in_place_a_smaller_one_does_not(tg):
    a, b = market("Первый"), market("Второй")
    stickers.sync()
    MarketSticker.objects.filter(question=a).update(prob=a.prob - 0.004)
    MarketSticker.objects.filter(question=b).update(prob=b.prob - 0.02)
    tg.calls.clear()
    stickers.sync()
    assert tg.methods() == ["replaceStickerInSet"]
    old = tg.calls[1][1]["old_sticker"] if tg.calls[0][0] == "getStickerSet" else None
    row = MarketSticker.objects.get(question=b)
    assert row.prob == pytest.approx(b.prob) and row.file_id == "F3" and old in ("F1", "F2")
    assert [s["file_id"] for s in tg.pack].index("F3") == ["F1", "F2"].index(old)


def test_the_week_chart_is_redrawn_after_a_day(tg):
    q = market()
    stickers.sync()
    MarketSticker.objects.update(drawn_at=timezone.now() - timedelta(hours=25))
    assert [(s.op, s.reason) for s in stickers.plan(timezone.now())] == [("replace", "свежий график")]


def test_a_settled_market_shows_its_outcome_then_leaves(tg):
    q, other = market("Сбудется"), market("Другой")
    stickers.sync()
    services.resolve(q, "yes")
    tg.calls.clear()
    stickers.sync()
    assert tg.methods() == ["replaceStickerInSet"]
    assert MarketSticker.objects.get(question=q).result == "yes"
    MarketSticker.objects.filter(question=q).update(drawn_at=timezone.now() - timedelta(hours=25))
    tg.calls.clear()
    stickers.sync()
    assert tg.methods() == ["deleteStickerFromSet"] and not MarketSticker.objects.filter(question=q).exists()
    assert len(tg.pack) == 1


def test_a_cancelled_market_leaves_at_once_but_never_the_last_sticker(tg):
    a, b = market("Отменят"), market("Останется")
    stickers.sync()
    services.annul(a)
    tg.calls.clear()
    stickers.sync()
    assert tg.methods() == ["deleteStickerFromSet"]
    services.annul(b)
    tg.calls.clear()
    stickers.sync()
    assert tg.methods() == [] and len(tg.pack) == 1


def test_a_market_waiting_for_its_outcome_keeps_its_last_price(tg):
    a, b = market("Ждёт итога"), market("Другой")
    stickers.sync()
    Question.objects.filter(pk=a.pk).update(deadline=timezone.now() - timedelta(minutes=1))
    assert stickers.plan(timezone.now()) == []


def test_limit_per_look_and_flood_control(tg, settings):
    for i in range(5):
        market(f"Рынок номер {i}")
    done = stickers.sync(limit=2)
    assert done["changes"] == 2 and done["left"] == 3
    tg.fail["addStickerToSet"] = 429
    tg.calls.clear()
    done = stickers.sync()
    assert done["changes"] == 0 and tg.methods().count("addStickerToSet") == 1


def test_a_pack_removed_outside_starts_over(tg):
    market()
    stickers.sync()
    tg.pack = None
    tg.calls.clear()
    stickers.sync()
    assert tg.methods() == ["createNewStickerSet"] and MarketSticker.objects.get().file_id == "F2"


def test_the_worker_looks_every_twenty_minutes_and_only_when_on(tg, settings):
    market()
    now = timezone.now()
    assert stickers.tick(now)["changes"] == 1
    assert stickers.tick(now + timedelta(minutes=5)) == 0
    assert stickers.tick(now + timedelta(minutes=21))["changes"] == 0
    settings.MARKET_STICKERS_OWNER = 0
    stickers._last_look = None
    assert stickers.tick(now + timedelta(hours=1)) == 0


# --- the command and the loop ---------------------------------------------------------------------

def test_command_dry_run_preview_and_run(tg, tmp_path, settings):
    q = market()
    out = StringIO()
    call_command("market_stickers", "--dry-run", stdout=out)
    assert f"add — рынок {q.pk}" in out.getvalue() and tg.methods() == []
    call_command("market_stickers", "--preview", str(tmp_path), stdout=StringIO())
    assert Image.open(tmp_path / f"market-{q.pk}.png").size == (512, 512)
    out = StringIO()
    call_command("market_stickers", stdout=out)
    assert "Изменений: 1" in out.getvalue() and "t.me/addstickers/chutye_markets_by_PredBot" in out.getvalue()
    settings.MARKET_STICKERS_ENABLED = False
    with pytest.raises(CommandError, match="выключен"):
        call_command("market_stickers", stdout=StringIO())


def test_premoderation_loop_runs_the_sticker_step():
    with patch("market.management.commands.run_premoderation.close_old_connections"), \
         patch("market.market_stickers.tick", return_value={"changes": 3}):
        out = StringIO()
        call_command("run_premoderation", "--once", stdout=out)
    assert "stickers: 3" in out.getvalue()
