"""Reproduce the hard case for the defense: one purchase sent several times must be charged once.

The Mini App gives every tap a new request_key and repeats a request with the same key after a network
error (miniapp/src/trade.ts, withNetworkRetry). This script does the same against a running local server:
two identical requests at once (a double tap), the same request again (the response was lost), then a new
tap with a new key. It prints the balance and the position before and after and exits with 1 on any mismatch.

Start the server as in README ("Попробовать"), then from the repository root:
    .venv/bin/python scripts/repeat_purchase.py
    .\\.venv\\Scripts\\python.exe scripts\\repeat_purchase.py        (Windows)

Only a local server is accepted: the script signs initData with the bot token from .env.
"""
import argparse
import json
import os
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse

import requests

ROOT = Path(__file__).resolve().parent.parent
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
AMOUNT = 20


def signed_init_data(telegram_id: int, name: str) -> str:
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    django.setup()
    from django.conf import settings
    from market.miniapp_auth import sign_init_data
    if not settings.TELEGRAM_BOT_TOKEN:
        sys.exit("В .env нет TELEGRAM_BOT_TOKEN: задайте любую строку, как в README.")
    user = json.dumps({"id": telegram_id, "first_name": name, "language_code": "ru"},
                      ensure_ascii=False, separators=(",", ":"))
    return sign_init_data({"auth_date": str(int(time.time())), "user": user}, settings.TELEGRAM_BOT_TOKEN)


class Api:
    def __init__(self, base: str, init_data: str):
        self.base = base.rstrip("/") + "/api/"
        self.headers = {"Authorization": f"tma {init_data}"}

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        # A fresh connection per call: parallel calls must not share one.
        response = requests.request(method, self.base + path, json=body, headers=self.headers, timeout=30)
        try:
            return response.status_code, response.json()
        except ValueError:
            return response.status_code, {"error": response.text[:200]}


def money(value) -> Decimal:
    return Decimal(str(value))


def show_state(api: Api, market_id: int, title: str) -> tuple[Decimal, Decimal]:
    _, me = api.call("GET", "me")
    _, market = api.call("GET", f"markets/{market_id}")
    position = market.get("my_position") or {}
    balance, spent = money(me["balance"]), money(position.get("spent", 0))
    print(f"   баланс: {balance}   вложено в рынок «{title}»: {spent}")
    return balance, spent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--base", default="http://127.0.0.1:8000", help="адрес локального сервера")
    parser.add_argument("--telegram-id", type=int, default=100000077, help="тестовый пользователь")
    args = parser.parse_args()
    if urlparse(args.base).hostname not in LOCAL_HOSTS:
        sys.exit("Скрипт работает только с локальным сервером.")

    api = Api(args.base, signed_init_data(args.telegram_id, "Проверка повтора"))
    code, session = api.call("POST", "session")
    if code != 200:
        sys.exit(f"Вход не удался ({code}): {session.get('error')}. Сервер запущен?")
    if money(session["me"]["balance"]) < 5 * AMOUNT:
        sys.exit("У тестового пользователя мало монет: укажите другой --telegram-id.")
    _, feed = api.call("GET", "markets?sort=new")
    market = next((m for m in feed["items"] if m["status"] == "open" and not m.get("submarkets")
                   and m["my_side"] is None), None)
    if market is None:
        sys.exit("Нет открытого рынка без позиции: выполните manage.py seed_miniapp --reset.")
    market_id, title = market["id"], market["title"]
    buy = f"markets/{market_id}/buy"

    print(f"До. Пользователь «Проверка повтора» (Telegram ID {args.telegram_id}), прогноз ДА на {AMOUNT}.")
    balance_before, spent_before = show_state(api, market_id, title)

    key = str(uuid.uuid4())
    body = {"side": "yes", "amount": AMOUNT, "request_key": key}
    print(f"\n1. Двойное нажатие: два одинаковых запроса одновременно, request_key {key[:8]}…")
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: api.call("POST", buy, body), range(2)))
    print("2. Ответ потерялся: приложение повторяет тот же запрос через 0,6 с.")
    time.sleep(0.6)
    replies.append(api.call("POST", buy, body))
    for number, (status, reply) in enumerate(replies, start=1):
        print(f"   запрос {number}: HTTP {status}, баланс в ответе {reply.get('balance', reply.get('error'))}")

    print("\nПосле трёх запросов с одним ключом:")
    balance_after, spent_after = show_state(api, market_id, title)

    failures = []
    if any(status != 200 for status, _ in replies):
        failures.append("не все запросы приняты")
    else:
        first = replies[0][1]
        cost = money(first["trade"]["cost"])
        bonus = money(first.get("granted", {}).get("amount", 0))
        if len({reply["balance"] for _, reply in replies}) != 1:
            failures.append("ответы показывают разный баланс")
        if balance_after != balance_before - cost + bonus:
            failures.append(f"баланс изменился на {balance_before - balance_after}, а не на {cost - bonus}")
        if spent_after - spent_before != cost:
            failures.append(f"вложено {spent_after - spent_before}, а одна сделка стоит {cost}")
        if not failures:
            print(f"   списано {cost} один раз" + (f", начислено {bonus} — бонус за первый прогноз дня" if bonus else ""))

    print("\n3. Новое нажатие — новый request_key: это новая покупка, и её списывают.")
    status, reply = api.call("POST", buy, {"side": "yes", "amount": AMOUNT, "request_key": str(uuid.uuid4())})
    balance_final, spent_final = show_state(api, market_id, title)
    if status != 200 or balance_final >= balance_after:
        failures.append("покупка с новым ключом не прошла")

    if failures:
        print("\nПРОВЕРКА НЕ ПРОЙДЕНА: " + "; ".join(failures))
        return 1
    print("\nПРОВЕРКА ПРОЙДЕНА: три запроса с одним ключом — одна сделка, новый ключ — вторая сделка.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
