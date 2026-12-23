"""Browser accounts. Telegram codes are issued only in the bot's private chat."""
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from . import services
from .identity import get_trader
from .miniapp_auth import TelegramSession, _new_referral_code, get_or_create_trader
from .models import TelegramAuth, Trader
from .telegram_auth import digest


@never_cache
def register(request):
    if request.user.is_authenticated:
        return redirect("/web/")
    form = UserCreationForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
                name = user.username[:100]
                trader = Trader.objects.create(user=user, name=name, pseudonym=name,
                                               balance=0, referral_code=_new_referral_code())
                services.grant_starter_pack(trader)
                services.skip_daily_reward_today(trader)
        except IntegrityError:
            form.add_error(None, "Не удалось создать аккаунт. Попробуйте другой логин.")
        else:
            login(request, user)
            return redirect("/web/")
    return render(request, "market/web_login.html", {"register": True, "form": form})


def _key(code, link):
    # Separate from legacy TelegramAuth tokens and from the other purpose.
    return digest(("web-link:" if link else "web-login:") + code.strip().lower())


def issue_code(chat_id, name, *, link):
    code = secrets.token_hex(10)
    now = timezone.now()
    TelegramAuth.objects.filter(expires_at__lte=now).delete()
    TelegramAuth.objects.create(token_hash=_key(code, link), telegram_id=chat_id,
                                first_name=name[:100], expires_at=now + timedelta(minutes=5))
    purpose = "привязки Telegram к профилю" if link else "входа на сайт"
    return (f"Код для {purpose} в Чутьё на 5 минут:\n{code}\n"
            "Введите его только на сайте Чутья. Никому не передавайте код.")


def _telegram_user(auth):
    trader = Trader.objects.select_for_update().filter(telegram_chat_id=auth.telegram_id).first()
    if not trader:
        session = TelegramSession({"id": auth.telegram_id, "first_name": auth.first_name}, "", 0)
        trader, created = get_or_create_trader(session)
        if created:
            services.skip_daily_reward_today(trader)
        trader = Trader.objects.select_for_update().get(pk=trader.pk)
    if not trader.user_id:
        trader.user = get_user_model().objects.create_user(username="tg_" + secrets.token_hex(16))
        trader.save(update_fields=["user"])
    return trader.user


@transaction.atomic
def _redeem(request, *, link):
    auth = TelegramAuth.objects.select_for_update().filter(
        token_hash=_key(request.POST.get("code", ""), link),
        expires_at__gt=timezone.now(), consumed=False, telegram_id__gt=0,
    ).first()
    if not auth:
        return "Код неверный или уже истёк. Запросите новый код у бота."
    auth.delete()
    if link:
        trader = Trader.objects.select_for_update().get(pk=get_trader(request).pk)
        if trader.telegram_chat_id or Trader.objects.filter(telegram_chat_id=auth.telegram_id).exists():
            return "Telegram уже связан с профилем. Выйдите и выберите «Войти через Telegram»."
        trader.telegram_chat_id = auth.telegram_id
        trader.save(update_fields=["telegram_chat_id"])
    else:
        user = _telegram_user(auth)
        if not user.is_active or user.is_staff or user.is_superuser:
            return "Вход через Telegram для этого аккаунта недоступен."
        login(request, user)
    return None


def _page(request, *, link):
    trader = get_trader(request) if link else None
    enabled = bool(settings.TELEGRAM_BOT_USERNAME and settings.TELEGRAM_BOT_TOKEN)
    purpose = "web_link" if link else "web_login"
    error = None
    if request.method == "POST" and enabled:
        try:
            error = _redeem(request, link=link)
        except IntegrityError:
            error = "Не удалось связать аккаунты. Запросите новый код."
        if not error:
            return redirect("web_account" if link else "/web/")
    return render(request, "market/web_telegram.html", {
        "account": link, "linked": trader and trader.telegram_chat_id,
        "bot": f"https://t.me/{settings.TELEGRAM_BOT_USERNAME}?start={purpose}" if enabled else "",
        "error": error,
    })


@never_cache
@login_required(login_url="web_login")
def account(request):
    return _page(request, link=True)


@never_cache
def telegram_login(request):
    if request.user.is_authenticated:
        return redirect("web_account")
    return _page(request, link=False)
