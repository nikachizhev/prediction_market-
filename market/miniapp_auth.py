"""Mini App authentication: the signed Telegram `initData` is the only proof of identity."""
from __future__ import annotations

import hashlib
import hmac
import json
import random
import re
import secrets
import time
from dataclasses import dataclass
from functools import wraps
from urllib.parse import parse_qsl

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect

from .models import Trader

PSEUDONYMS = [
    "Капибара", "Енот", "Сова", "Лис", "Барсук", "Выдра", "Ёж", "Пингвин", "Панда", "Кит",
    "Филин", "Бобр", "Хомяк", "Тюлень", "Лемур", "Коала", "Сурикат", "Альпака", "Ласка", "Белка",
]


class InvalidInitData(Exception):
    pass


@dataclass
class TelegramSession:
    user: dict
    start_param: str
    auth_date: int


def _secret_key(bot_token: str) -> bytes:
    return hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()


def sign_init_data(fields: dict[str, str], bot_token: str) -> str:
    """Build a signed initData string (dev tooling and tests)."""
    from urllib.parse import urlencode
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    digest = hmac.new(_secret_key(bot_token), check.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": digest})


def verify_init_data(init_data: str, bot_token: str | None = None, *, max_age: int | None = None,
                     now: float | None = None) -> TelegramSession:
    """Check the HMAC per https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app."""
    bot_token = settings.TELEGRAM_BOT_TOKEN if bot_token is None else bot_token
    max_age = settings.TELEGRAM_INIT_DATA_MAX_AGE if max_age is None else max_age
    if getattr(settings, "DEBUG", False):
        max_age = 100 * 365 * 86400  # do not expire dev mock initData locally
    if not bot_token:
        raise InvalidInitData("Бот не настроен.")
    if not init_data:
        raise InvalidInitData("Откройте приложение из Telegram.")
    pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=False)
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise InvalidInitData("Неверная подпись Telegram.")
    received = fields.pop("hash", "")
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    expected = hmac.new(_secret_key(bot_token), check.encode(), hashlib.sha256).hexdigest()
    if not received or not hmac.compare_digest(expected.encode(), received.encode()):
        raise InvalidInitData("Неверная подпись Telegram.")
    try:
        auth_date = int(fields.get("auth_date", ""))
        user = json.loads(fields.get("user", ""))
        user_id = int(user["id"])
    except (ValueError, KeyError, TypeError):
        raise InvalidInitData("Неверные данные Telegram.") from None
    if (now if now is not None else time.time()) - auth_date > max_age:
        raise InvalidInitData("Сессия устарела. Откройте приложение заново.")
    if user_id <= 0 or user.get("is_bot"):
        raise InvalidInitData("Неверные данные Telegram.")
    return TelegramSession(user=user, start_param=fields.get("start_param", ""), auth_date=auth_date)


def _full_name(user: dict) -> str:
    name = " ".join(part for part in (user.get("first_name", ""), user.get("last_name", "")) if part).strip()
    return (name or "Участник")[:100]


def _new_referral_code() -> str:
    while True:
        code = secrets.token_urlsafe(6).replace("-", "a").replace("_", "b")[:8]
        if not Trader.objects.filter(referral_code=code).exists():
            return code


def _referrer(start_param: str) -> Trader | None:
    """`ref_<code>`, a market link `ref_<code>-m<id>`, a brag card's `ref_<code>-b<id>` (spec E12.5)
    or a challenge's `ch_<code>`; a plain `m<id>` has no inviter."""
    if start_param.startswith("ch_"):
        from .models import Challenge
        challenge = Challenge.objects.select_related("author").filter(code=start_param[3:]).first()
        return challenge.author if challenge else None
    if not start_param.startswith("ref_"):
        return None
    code, sep, target = start_param[4:].partition("-")
    if not code or (sep and not (target[:1] in ("m", "b") and target[1:].isdigit())):
        return None
    return Trader.objects.filter(referral_code=code).first()


# The button of a broadcast (spec E12.6): `bc_<name>` opens the feed, `bc_<name>-m<id>` a market.
BROADCAST_START = re.compile(r"^bc_([A-Za-z0-9-]{1,32}?)(?:-m(\d+))?$")


def broadcast_from_start_param(start_param: str) -> tuple[str, int | None] | None:
    """(name, market id or None) of a broadcast link; None for anything else."""
    match = BROADCAST_START.match(start_param or "")
    if not match:
        return None
    return match.group(1), int(match.group(2)) if match.group(2) else None


def brag_market(start_param: str) -> int | None:
    """The market of a brag card's link `ref_<code>-b<id>`; None for any other start_param."""
    if not start_param.startswith("ref_"):
        return None
    code, sep, target = start_param[4:].partition("-")
    if not code or not sep or target[:1] != "b" or not target[1:].isdigit():
        return None
    return int(target[1:]) or None


def _log_brag_open(trader: Trader, session: TelegramSession, created: bool) -> None:
    market = brag_market(session.start_param)
    if market is not None:
        from .events import BRAG_OPEN, log_event
        log_event(trader, BRAG_OPEN, {"market": market, "new": created})


def get_or_create_trader(session: TelegramSession) -> tuple[Trader, bool]:
    """One account per Telegram ID; the starter pack and the inviter are set only on creation."""
    from .services import grant_starter_pack
    user = session.user
    telegram_id = int(user["id"])
    trader = Trader.objects.filter(telegram_chat_id=telegram_id).first()
    for _attempt in range(3):
        if trader is not None:
            break
        try:
            with transaction.atomic():
                trader = Trader.objects.create(
                    telegram_chat_id=telegram_id, name=_full_name(user),
                    pseudonym=f"{random.choice(PSEUDONYMS)} {telegram_id % 1000:03d}",
                    telegram_username=(user.get("username") or "")[:64],
                    photo_url=(user.get("photo_url") or "")[:500],
                    referral_code=_new_referral_code(), referred_by=_referrer(session.start_param),
                    balance=0,
                )
                grant_starter_pack(trader)
        except IntegrityError:
            # Either a parallel first open created the account, or the referral code collided: retry.
            trader = Trader.objects.filter(telegram_chat_id=telegram_id).first()
        else:
            trader.refresh_from_db()
            return trader, True
    if trader is None:
        raise InvalidInitData("Не удалось создать аккаунт. Попробуйте ещё раз.")
    changed = []
    for field, value in (("name", _full_name(user)), ("telegram_username", (user.get("username") or "")[:64]),
                         ("photo_url", (user.get("photo_url") or "")[:500])):
        if getattr(trader, field) != value:
            setattr(trader, field, value)
            changed.append(field)
    if not trader.referral_code:
        trader.referral_code = _new_referral_code()
        changed.append("referral_code")
    if changed:
        trader.save(update_fields=changed)
    return trader, False


def authenticate(request, *, create: bool = False) -> tuple[Trader, TelegramSession, bool]:
    """Only the session endpoint creates accounts, so it alone sees a newcomer (starter pack, onboarding)."""
    from django.db import OperationalError
    header = request.headers.get("Authorization", "")
    scheme, _, init_data = header.partition(" ")
    if getattr(settings, "DEBUG", False) and (not header or scheme.lower() != "tma"):
        session = TelegramSession(user={"id": 1001, "first_name": "Nika", "username": "nika"}, start_param="", auth_date=int(time.time()))
    else:
        if scheme.lower() != "tma":
            raise InvalidInitData("Откройте приложение из Telegram.")
        session = verify_init_data(init_data.strip())
    if not create:
        trader = Trader.objects.filter(telegram_chat_id=int(session.user["id"])).first()
        if trader is None:
            raise InvalidInitData("Откройте приложение заново.")
        return trader, session, False
    for attempt in range(3):
        try:
            trader, created = get_or_create_trader(session)
            _log_brag_open(trader, session, created)
            return trader, session, created
        except OperationalError:
            # Two simultaneous first opens can deadlock in PostgreSQL; the retry finds the account.
            if attempt == 2:
                raise
    raise AssertionError("unreachable")


def api_view(view=None, *, create: bool = False):
    """JSON endpoint authenticated by initData; sets request.trader and request.telegram."""
    if view is None:
        return lambda v: api_view(v, create=create)

    @csrf_protect
    def website(request, *args, **kwargs):
        from .identity import get_trader

        if not settings.LEGACY_SITE_ENABLED or not request.user.is_authenticated:
            return JsonResponse({"error": "Войдите в аккаунт на сайте."}, status=401)
        trader = get_trader(request)
        request.trader = trader
        request.telegram = TelegramSession(user={}, start_param="", auth_date=0)
        request.trader_created = False
        return view(request, *args, **kwargs)

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.headers.get("X-Market-Client") == "web":
            return website(request, *args, **kwargs)
        try:
            trader, session, created = authenticate(request, create=create)
        except InvalidInitData as exc:
            return JsonResponse({"error": str(exc)}, status=401)
        request.trader = trader
        request.telegram = session
        request.trader_created = created
        return view(request, *args, **kwargs)
    return wrapper
